// Native transport WebSocket bridge (ws://127.0.0.1:8765).
//
// On mac/linux the C++ DeckLink engine owns this port and speaks the transport
// protocol that the GUI's useDeckLinkCanvasStream hook expects:
//
//   in  {"cmd":"play",  "time":t, "speed":s, "loop":bool,
//        "mark_in":f|null, "mark_out":f|null}
//       {"cmd":"pause", "time":t}
//       {"cmd":"scrub", "time":t, "frame":n}
//       {"cmd":"speed", "speed":s}
//   out {"event":"timeupdate","type":"timeupdate","time":t}
//       {"event":"seek_ack","type":"seek_ack","time":t}
//       {"event":"paused", "type":"paused", "time":t}
//       {"event":"ended",  "type":"ended",  "time":t}
//
// The Windows engine build is minimal (UDP play/pause/seek only), so this
// module re-implements the same socket + protocol on the Tauri side and drives
// the vf-decklink native transport controller (frame-step stepping for
// shuttle/reverse, native play for 1x). The engine simply hosts the SDI output.
//
// Event fan-out design: vf-decklink's transport events are consumed by one
// dedicated std::thread which fans each event out to a per-connection
// tokio::sync::mpsc queue (bounded, non-blocking try_send; a full queue just
// drops the stale timeupdate — a later one always follows). Each connection
// runs two independent tasks: a writer draining the queue into the WS sink and
// a reader dispatching incoming commands. No tokio broadcast, no select!.
use futures_util::{SinkExt, StreamExt};
use serde_json::json;
use std::net::SocketAddr;
use std::sync::{Arc, Mutex};
use tokio::net::TcpListener;
use tokio::sync::mpsc;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::accept_async;

const WS_PORT: u16 = 8765;

/// Append to the shared %TEMP%\loaderflow_transport.log diagnostic file so WS
/// server activity can be traced end-to-end (client connect, events forwarded,
/// commands received) without a visible console.
fn wlog(msg: &str) {
    use std::io::Write;
    if let Ok(ms) = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH) {
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(std::env::temp_dir().join("loaderflow_transport.log"))
        {
            let _ = writeln!(f, "[{}] {}", ms.as_millis(), msg);
        }
    }
}

/// Registered per-connection outbound queues (owner: the fan-out thread).
static CONN_TXS: Mutex<Vec<Arc<mpsc::Sender<String>>>> = Mutex::new(Vec::new());

/// Lazily starts the fan-out thread that relays vf-decklink transport events to
/// every connected WebSocket client.
fn ensure_fanout() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        std::thread::Builder::new()
            .name("decklink-ws-fanout".to_string())
            .spawn(move || {
                let ev_rx = vf_decklink::subscribe_transport_events();
                let mut drops: u64 = 0;
                loop {
                    match ev_rx.recv() {
                        Ok(ev) => {
                            let msg = translate_event(&ev);
                            let guard = match CONN_TXS.lock() {
                                Ok(g) => g,
                                Err(_) => continue,
                            };
                            for tx in guard.iter() {
                                if tx.try_send(msg.clone()).is_err() {
                                    drops += 1;
                                    if drops % 100 == 1 {
                                        wlog(&format!("WS fanout drop total={}", drops));
                                    }
                                }
                            }
                        }
                        Err(_) => break,
                    }
                }
            })
            .ok();
    });
}

fn translate_event(ev: &vf_decklink::TransportEvent) -> String {
    match ev {
        vf_decklink::TransportEvent::TimeUpdate(t) => {
            json!({"event": "timeupdate", "type": "timeupdate", "time": t}).to_string()
        }
        vf_decklink::TransportEvent::SeekAck(t) => {
            json!({"event": "seek_ack", "type": "seek_ack", "time": t}).to_string()
        }
        vf_decklink::TransportEvent::Paused(t) => {
            json!({"event": "paused", "type": "paused", "time": t}).to_string()
        }
        vf_decklink::TransportEvent::Ended(t) => {
            json!({"event": "ended", "type": "ended", "time": t}).to_string()
        }
    }
}

async fn handle_connection(stream: tokio::net::TcpStream, peer: SocketAddr) {
    let ws = match accept_async(stream).await {
        Ok(ws) => ws,
        Err(e) => {
            eprintln!("[DeckLink WS] Handshake failed from {}: {}", peer, e);
            return;
        }
    };
    println!("[DeckLink WS] Client connected: {}", peer);
    wlog(&format!("WS client + {}", peer));

    let init = json!({
        "event": "timeupdate",
        "type": "timeupdate",
        "time": vf_decklink::current_playback_time()
    })
    .to_string();
    let (mut write, mut read) = ws.split();
    if write.send(Message::Text(init)).await.is_err() {
        return;
    }

    let (out_tx, mut out_rx) = mpsc::channel::<String>(512);
    let shared = Arc::new(out_tx);
    if let Ok(mut guard) = CONN_TXS.lock() {
        guard.push(shared.clone());
    }

    // Writer task: drain the queue into the WS sink.
    let writer = async move {
        let mut outn: u64 = 0;
        while let Some(msg) = out_rx.recv().await {
            outn = outn.wrapping_add(1);
            if outn % 40 == 1 {
                wlog(&format!(
                    "WS out->{} #{} {}",
                    peer,
                    outn,
                    msg.chars().take(60).collect::<String>()
                ));
            }
            if write.send(Message::Text(msg)).await.is_err() {
                break;
            }
        }
    };
    tauri::async_runtime::spawn(writer);

    // Reader task: dispatch incoming commands. Replies go back through the
    // same queue so the single writer owns the sink.
    loop {
        match read.next().await {
            Some(Ok(Message::Text(text))) => {
                wlog(&format!("WS in {}", text.chars().take(140).collect::<String>()));
                if let Some(reply) = handle_command(&text) {
                    let _ = shared.try_send(reply);
                }
            }
            Some(Ok(Message::Binary(_))) | Some(Ok(Message::Ping(_))) | Some(Ok(Message::Pong(_))) => {}
            Some(Ok(Message::Close(_))) | Some(Err(_)) | None => break,
            Some(Ok(_)) => {}
        }
    }

    if let Ok(mut guard) = CONN_TXS.lock() {
        guard.retain(|a| !Arc::ptr_eq(a, &shared));
    }
    println!("[DeckLink WS] Client disconnected: {}", peer);
    wlog(&format!("WS client - {}", peer));
}

async fn run_decklink_ws_server() {
    ensure_fanout();
    let listener = match TcpListener::bind(format!("127.0.0.1:{}", WS_PORT)).await {
        Ok(l) => l,
        Err(e) => {
            eprintln!("[DeckLink WS] Failed to bind {}: {}", WS_PORT, e);
            return;
        }
    };
    let loc = listener.local_addr().unwrap();
    println!("[DeckLink WS] Native transport server listening on ws://{}", loc);
    wlog("WS server listening");

    loop {
        match listener.accept().await {
            Ok((stream, peer)) => {
                tauri::async_runtime::spawn(async move {
                    handle_connection(stream, peer).await;
                });
            }
            Err(e) => {
                eprintln!("[DeckLink WS] Accept error: {}", e);
            }
        }
    }
}

fn handle_command(text: &str) -> Option<String> {
    let v: serde_json::Value = match serde_json::from_str(text) {
        Ok(v) => v,
        Err(_) => return None,
    };
    let cmd = v.get("cmd").and_then(|c| c.as_str()).unwrap_or("");
    match cmd {
        "play" => {
            let _ = vf_decklink::play(&v);
            Some(json!({"event":"ack","cmd":"play","ok":true}).to_string())
        }
        "pause" => {
            let _ = vf_decklink::pause(&v);
            Some(json!({"event":"ack","cmd":"pause","ok":true}).to_string())
        }
        "scrub" | "seek" => {
            let _ = vf_decklink::seek(&v);
            Some(json!({"event":"ack","cmd":"scrub","ok":true}).to_string())
        }
        "speed" => {
            let _ = vf_decklink::speed(&v);
            Some(json!({"event":"ack","cmd":"speed","ok":true}).to_string())
        }
        "request_frame" => {
            Some(json!({"event":"ack","cmd":"request_frame","ok":true}).to_string())
        }
        _ => None,
    }
}

/// Spawned once from the Tauri setup hook.
pub fn spawn_decklink_ws() {
    tauri::async_runtime::spawn(run_decklink_ws_server());
}