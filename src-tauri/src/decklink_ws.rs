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
// Two independent fan-out threads broadcast to every connected client:
//   1. transport timeline events as JSON text (`translate_event`)
//   2. native BGRA preview frames as binary `LFPV` blobs — the identical bytes
//      just pushed to SDI (false color included), so reverse/shuttle preview
//      stays frame-for-frame in sync with the monitor on the minimal Windows
//      build (the C++ engine would normally do this).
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

/// One outbound item on a connection queue. Transport timeline updates travel
/// as JSON text; native BGRA preview frames (the same bytes sent to SDI, false
/// color included) travel as a binary `LFPV` blob so reverse/shuttle preview
/// stays frame-for-frame in sync with the monitor on the minimal Windows build.
pub(crate) enum OutMsg {
    Text(String),
    Binary(Vec<u8>),
}

/// Registered per-connection outbound queues (owner: the fan-out threads).
static CONN_TXS: Mutex<Vec<Arc<mpsc::Sender<OutMsg>>>> = Mutex::new(Vec::new());

/// Lazily starts the transport fan-out thread that relays vf-decklink transport
/// events to every connected WebSocket client as JSON.
fn ensure_text_fanout() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        std::thread::Builder::new()
            .name("decklink-text-fanout".to_string())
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
                                if tx.try_send(OutMsg::Text(msg.clone())).is_err() {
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

/// Lazily starts the preview fan-out thread that subscribes to the native BGRA
/// frames just pushed to SDI and relays each one as a binary `LFPV` blob to
/// every connected GUI client. A full queue simply drops the frame — a newer
/// one always follows (false color included, byte-for-byte with the monitor).
fn ensure_preview_fanout() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        std::thread::Builder::new()
            .name("decklink-preview-fanout".to_string())
            .spawn(move || {
                let prev_rx = vf_decklink::subscribe_preview_frames();
                loop {
                    match prev_rx.recv() {
                        Ok(frame) => {
                            let mut blob =
                                Vec::with_capacity(16 + frame.width as usize * frame.height as usize * 4);
                            blob.extend_from_slice(b"LFPV");
                            blob.push(0); // header version
                            blob.push(frame.fmt);
                            blob.push(if frame.flip { 1 } else { 0 });
                            blob.push(0); // reserved
                            blob.extend_from_slice(&frame.width.to_le_bytes());
                            blob.extend_from_slice(&frame.height.to_le_bytes());
                            blob.extend_from_slice(&(frame.pts_ms as i32).to_le_bytes());
                            blob.extend_from_slice(&frame.bgra);
                            let guard = match CONN_TXS.lock() {
                                Ok(g) => g,
                                Err(_) => continue,
                            };
                            for tx in guard.iter() {
                                let _ = tx.try_send(OutMsg::Binary(blob.clone()));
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

fn handle_command(text: &str) -> Option<String> {
    let v: serde_json::Value = match serde_json::from_str(text) {
        Ok(v) => v,
        Err(_) => return None,
    };
    let cmd = v.get("cmd").and_then(|c| c.as_str()).unwrap_or("");
    // Honest ack: forward the transport call's own {"ok": bool, "error"?} verdict
    // instead of the old unconditional `"ok": true`, which lied about failures
    // like "Not streaming" / "No video file available". Failures are traced to
    // the transport log for post-mortems.
    fn ack(cmd: &str, mut r: serde_json::Value) -> String {
        let ok = r.get("ok").and_then(|x| x.as_bool()).unwrap_or(false);
        if !ok {
            wlog(&format!(
                "WS ack FAIL cmd={} err={}",
                cmd,
                r.get("error").and_then(|e| e.as_str()).unwrap_or("?")
            ));
        }
        if let Some(obj) = r.as_object_mut() {
            obj.insert("event".to_string(), json!("ack"));
            obj.insert("cmd".to_string(), json!(cmd));
        }
        r.to_string()
    }
    match cmd {
        "start" => match vf_decklink::start_playout_full(&v) {
            Ok(r) => Some(json!({"event":"ack","cmd":"start","ok":true,"status":r}).to_string()),
            Err(e) => {
                wlog(&format!("WS ack FAIL cmd=start err={}", e));
                Some(json!({"event":"ack","cmd":"start","ok":false,"error":e}).to_string())
            }
        },
        "play" => Some(ack(cmd, vf_decklink::play(&v))),
        "pause" => Some(ack(cmd, vf_decklink::pause(&v))),
        "scrub" | "seek" => Some(ack(cmd, vf_decklink::seek(&v))),
        "speed" => Some(ack(cmd, vf_decklink::speed(&v))),
        "request_frame" => {
            // Re-send the cached last SDI frame so the GUI canvas is not blank
            // right after connect; honest reply when nothing was rendered yet.
            let r = if vf_decklink::rebroadcast_last_preview() {
                json!({"ok": true, "rebroadcast": true})
            } else {
                json!({"ok": false, "error": "No preview frame captured yet"})
            };
            Some(ack(cmd, r))
        }
        _ => None,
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

    let (out_tx, mut out_rx) = mpsc::channel::<OutMsg>(512);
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
                let sample = match &msg {
                    OutMsg::Text(m) => m.chars().take(60).collect::<String>(),
                    OutMsg::Binary(b) => format!("binary {}B", b.len()),
                };
                wlog(&format!("WS out->{} #{} {}", peer, outn, sample));
            }
            let ws_msg = match msg {
                OutMsg::Text(m) => Message::Text(m),
                OutMsg::Binary(b) => Message::Binary(b.into()),
            };
            if write.send(ws_msg).await.is_err() {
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
                    let _ = shared.try_send(OutMsg::Text(reply));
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
    ensure_text_fanout();
    ensure_preview_fanout();
    // Retry instead of giving up silently: a transiently occupied port (stale
    // process, second instance) used to disable the native transport bridge for
    // the WHOLE session with only one console line nobody sees — GUI scrubs then
    // go nowhere (sendScrub has no HTTP fallback). Log on the first failure and
    // every ~30 s afterwards to keep the log readable.
    let mut bind_attempt: u32 = 0;
    let listener = loop {
        match TcpListener::bind(format!("127.0.0.1:{}", WS_PORT)).await {
            Ok(l) => break l,
            Err(e) => {
                bind_attempt += 1;
                if bind_attempt == 1 || bind_attempt % 15 == 0 {
                    eprintln!("[DeckLink WS] Failed to bind {}: {} (retrying)", WS_PORT, e);
                    wlog(&format!("WS bind {} failed: {} (retrying)", WS_PORT, e));
                }
                tokio::time::sleep(std::time::Duration::from_secs(2)).await;
            }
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

/// Spawned once from the Tauri setup hook.
pub fn spawn_decklink_ws() {
    tauri::async_runtime::spawn(run_decklink_ws_server());
}
