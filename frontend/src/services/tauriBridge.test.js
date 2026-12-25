import test from 'node:test';
import assert from 'node:assert/strict';
import { apiFetch, workspaceApiUrl } from './tauriBridge.js';

function mockTauri(invoke) {
  const oldWindow = globalThis.window;
  const oldFetch = globalThis.fetch;
  globalThis.window = { __TAURI_INTERNALS__: { invoke } };
  return () => {
    globalThis.window = oldWindow;
    globalThis.fetch = oldFetch;
  };
}

test('native formats bypass HTTP; proxy receives nested req; browser uses HTTP', async () => {
  const oldWindow = globalThis.window;
  const oldFetch = globalThis.fetch;
  const calls = [];
  const formats = { formats: [{ id: 'arri_logc3', label: 'ARRI LogC3' }] };
  let fail = false;
  globalThis.window = { __TAURI_INTERNALS__: { invoke: async (cmd, args) => {
    calls.push({ cmd, args });
    if (fail) throw new Error('native failure');
    return cmd === 'color_get_formats' ? formats : { status: 200, body: {} };
  } } };
  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };
  try {
    const response = await apiFetch('/api/color/formats');
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), formats);
    assert.equal(calls[0].cmd, 'color_get_formats');
    fail = true;
    await assert.rejects(apiFetch('/api/color/formats'), /native failure/);
    fail = false;
    const proxyHeaders = new Headers([['X-Test', '1'], ['x-other', '2']]);
    await apiFetch('/api/example', { method: 'POST', body: '{}', headers: proxyHeaders });
    assert.deepEqual(calls.at(-1).args.req, {
      path: '/api/example', method: 'POST', body: '{}',
      headers: { 'x-test': '1', 'x-other': '2' },
    });
    fail = true;
    await assert.rejects(apiFetch('/api/example', { method: 'POST', body: '{}' }), /native failure/);
    globalThis.fetch = async (url) => {
      assert.equal(url, 'http://127.0.0.1:8000/api/example');
      return new Response('{"ok":true}');
    };
    await assert.doesNotReject(apiFetch('/api/example'));
    assert.equal(calls.at(-1).cmd, 'invoke_backend');
    fail = false;
    const seenBodies = [];
    globalThis.fetch = async (url, options) => {
      assert.equal(url, 'http://127.0.0.1:8000/api/upload');
      seenBodies.push(options.body);
      return new Response('{}');
    };
    const bodies = [{ not: 'a string' }, { [Symbol.toStringTag]: 'FormData' }];
    for (const nonStringBody of bodies) {
      await apiFetch('/api/upload', { method: 'POST', body: nonStringBody });
    }
    assert.deepEqual(seenBodies, bodies);
    const controller = new AbortController();
    const fetchCallsBefore = calls.length;
    globalThis.fetch = async (url, options) => {
      assert.equal(options.signal, controller.signal);
      return new Response('{}');
    };
    await apiFetch('/api/example', { signal: controller.signal });
    assert.equal(calls.length, fetchCallsBefore);
    delete globalThis.window;
    globalThis.fetch = async (url) => {
      assert.equal(url, 'http://127.0.0.1:8000/api/color/formats');
      return new Response(JSON.stringify(formats));
    };
    assert.deepEqual(await (await apiFetch('/api/color/formats')).json(), formats);
  } finally {
    globalThis.window = oldWindow;
    globalThis.fetch = oldFetch;
  }
});

test('workspace directory encoding preserves Unicode and relative asset base', () => {
  const dir = '/tmp/Proyek 日本';
  const url = new URL(workspaceApiUrl(dir, 'reports/HTML/report.html', 't=1'));
  assert.equal(Buffer.from(url.pathname.split('/')[3], 'base64url').toString(), dir);
  assert.equal(new URL('image.jpg', url).pathname, url.pathname.replace('report.html', 'image.jpg'));
});


test('native video scan decodes queries and preserves errors without HTTP retry', async () => {
  const oldWindow = globalThis.window;
  const oldFetch = globalThis.fetch;
  let fail = false;
  let lastCall;
  globalThis.window = { __TAURI_INTERNALS__: { invoke: async (cmd, args) => {
    lastCall = { cmd, args };
    if (fail) throw new Error('scan worker failed');
    return { status: 404, body: { detail: 'Path not found' } };
  } } };
  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };
  try {
    const path = '/tmp/Camera 日本 + # &';
    const route = `/api/fs/list_videos?path=ignored&path=${encodeURIComponent(path)}`;
    const response = await apiFetch(route);
    assert.deepEqual(lastCall, { cmd: 'fs_list_videos', args: { path } });
    assert.equal(response.ok, false);
    assert.equal(response.status, 404);
    assert.deepEqual(await response.json(), { detail: 'Path not found' });
    await apiFetch('/api/fs/list_videos');
    assert.equal(lastCall.args.path, null);
    await apiFetch('/api/fs/list_videos?path=');
    assert.equal(lastCall.args.path, '');
    fail = true;
    await assert.rejects(apiFetch(route), /scan worker failed/);
    fail = false;
    await apiFetch(route, { method: 'POST' });
    assert.equal(lastCall.cmd, 'invoke_backend');
    delete globalThis.window;
    globalThis.fetch = async (url) => {
      assert.equal(url, `http://127.0.0.1:8000${route}`);
      return new Response('{"videos":[]}');
    };
    assert.deepEqual(await (await apiFetch(route)).json(), { videos: [] });
  } finally {
    globalThis.window = oldWindow;
    globalThis.fetch = oldFetch;
  }
});

test('native fs/list maps FastAPI 404/403 contract without HTTP retry', async () => {
  const restore = mockTauri(async (cmd, args) => {
    if (cmd !== 'list_directory') throw new Error(`unexpected ${cmd}`);
    if (args.path === '/missing') throw new Error('Path not found');
    if (args.path === '/locked') throw new Error('Permission denied (os error 13)');
    return { current_path: args.path, parent_path: '/', items: [], current_project: null };
  });
  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };
  try {
    const ok = await apiFetch('/api/fs/list?path=%2Ftmp&path=%2Fpicked');
    assert.equal(ok.status, 200);
    assert.equal((await ok.json()).current_path, '/picked');
    await apiFetch('/api/fs/list');
    const missing = await apiFetch('/api/fs/list?path=/missing');
    assert.equal(missing.ok, false);
    assert.equal(missing.status, 404);
    assert.deepEqual(await missing.json(), { detail: 'Path not found' });
    const locked = await apiFetch('/api/fs/list?path=/locked');
    assert.equal(locked.status, 403);
    assert.deepEqual(await locked.json(), { detail: 'Permission denied (os error 13)' });
  } finally {
    restore();
  }
});

test('native scan_root accepts both body keys and never retries over HTTP', async () => {
  const calls = [];
  const restore = mockTauri(async (cmd, args) => {
    calls.push({ cmd, args });
    return { projects: [{ title: 'Ep One', path: args.targetDir, type: 'series' }] };
  });
  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };
  try {
    const first = await apiFetch('/api/project/scan_root', {
      method: 'POST', body: JSON.stringify({ target_dir: '/series' }),
    });
    assert.deepEqual((await first.json()).projects[0].path, '/series');
    await apiFetch('/api/project/scan_root', {
      method: 'POST', body: JSON.stringify({ targetDir: '/movie' }),
    });
    assert.deepEqual(calls.at(-1), { cmd: 'scan_root', args: { targetDir: '/movie' } });
    await apiFetch('/api/project/scan_root', { method: 'POST' });
    assert.deepEqual(calls.at(-1), { cmd: 'scan_root', args: { targetDir: null } });
    await assert.rejects(
      apiFetch('/api/project/scan_root', { method: 'POST', body: 'not-json{' }),
      /Invalid native scan_root request body/,
    );
  } finally {
    restore();
  }
});

test('native LUT endpoints bypass HTTP and never retry', async () => {
  const calls = [];
  const fakeLuts = { luts: [{ name: 'ARRI/Look.cube', path: '/p/ARRI/Look.cube', brand: 'ARRI' }], path: '/p' };
  const fakeStatus = { status: 'ok', counts: { ARRI: 1, SONY: 0 }, path: '/p' };
  const fakeOpen = { success: true, path: '/p' };

  const restore = mockTauri(async (cmd, args) => {
    calls.push({ cmd, args });
    if (cmd === 'list_luts') return fakeLuts;
    if (cmd === 'get_lut_status') return fakeStatus;
    if (cmd === 'open_lut_folder') return fakeOpen;
    if (cmd === 'restore_factory_presets') return fakeStatus;
    throw new Error(`Unexpected command ${cmd}`);
  });

  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };

  try {
    // 1. GET /api/luts
    const resLuts = await apiFetch('/api/luts?dir=/custom/luts');
    assert.equal(resLuts.status, 200);
    assert.deepEqual(await resLuts.json(), fakeLuts);
    assert.deepEqual(calls.at(-1), { cmd: 'list_luts', args: { customDir: '/custom/luts' } });

    await apiFetch('/api/luts');
    assert.deepEqual(calls.at(-1), { cmd: 'list_luts', args: { customDir: null } });

    // 2. GET /api/luts/status
    const resStatus = await apiFetch('/api/luts/status');
    assert.equal(resStatus.status, 200);
    assert.deepEqual(await resStatus.json(), fakeStatus);
    assert.deepEqual(calls.at(-1), { cmd: 'get_lut_status', args: {} });

    // 3. POST /api/luts/open_folder
    const resOpen = await apiFetch('/api/luts/open_folder', {
      method: 'POST',
      body: JSON.stringify({ custom_dir: '/custom/dir' }),
    });
    assert.equal(resOpen.status, 200);
    assert.deepEqual(await resOpen.json(), fakeOpen);
    assert.deepEqual(calls.at(-1), { cmd: 'open_lut_folder', args: { customDir: '/custom/dir' } });

    // 4. POST /api/luts/restore_factory_presets
    const resRestore = await apiFetch('/api/luts/restore_factory_presets', { method: 'POST' });
    assert.equal(resRestore.status, 200);
    assert.deepEqual(await resRestore.json(), fakeStatus);
    assert.deepEqual(calls.at(-1), { cmd: 'restore_factory_presets', args: {} });
  } finally {
    restore();
  }
});

test('native metadata and CDL endpoints bypass HTTP and never retry', async () => {
  const calls = [];
  const fakeMetadata = { project_metadata: { project_title: 'Film' }, clips: [{ id: '1', name: 'A.mov' }] };
  const fakeLooks = { '1': { slope: [1, 1, 1] } };
  const fakeSaveCdl = { ok: true, clip_id: '1', is_neutral: false, looks: fakeLooks };

  const restore = mockTauri(async (cmd, args) => {
    calls.push({ cmd, args });
    if (cmd === 'load_metadata') return fakeMetadata;
    if (cmd === 'load_session_looks') return fakeLooks;
    if (cmd === 'save_metadata') return null;
    if (cmd === 'color_cdl_save') return fakeSaveCdl;
    throw new Error(`Unexpected command ${cmd}`);
  });

  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };

  try {
    // 1. GET /api/metadata
    const resMeta = await apiFetch('/api/metadata?dest_dir=/Volumes/proj');
    assert.equal(resMeta.status, 200);
    assert.deepEqual(await resMeta.json(), fakeMetadata);
    assert.deepEqual(calls.at(-1), { cmd: 'load_metadata', args: { destDir: '/Volumes/proj' } });

    // 2. GET /api/color/cdl/looks
    const resLooks = await apiFetch('/api/color/cdl/looks?dest_dir=/Volumes/proj');
    assert.equal(resLooks.status, 200);
    assert.deepEqual(await resLooks.json(), { ok: true, looks: fakeLooks });
    assert.deepEqual(calls.at(-1), { cmd: 'load_session_looks', args: { destDir: '/Volumes/proj' } });

    // 3. POST /api/metadata/save
    const resSaveMeta = await apiFetch('/api/metadata/save', {
      method: 'POST',
      body: JSON.stringify({ dest_dir: '/Volumes/proj', data: fakeMetadata }),
    });
    assert.equal(resSaveMeta.status, 200);
    assert.deepEqual(await resSaveMeta.json(), { ok: true });
    assert.deepEqual(calls.at(-1), { cmd: 'save_metadata', args: { destDir: '/Volumes/proj', project: fakeMetadata } });

    // 4. POST /api/color/cdl/save
    const cdlPayload = { dest_dir: '/Volumes/proj', clip_id: '1', slope: [1.2, 1.0, 0.8] };
    const resCdl = await apiFetch('/api/color/cdl/save', {
      method: 'POST',
      body: JSON.stringify(cdlPayload),
    });
    assert.equal(resCdl.status, 200);
    assert.deepEqual(await resCdl.json(), fakeSaveCdl);
    assert.deepEqual(calls.at(-1), { cmd: 'color_cdl_save', args: { payload: cdlPayload } });
  } finally {
    restore();
  }
});

test('native job status and cancel endpoints bypass HTTP and never retry', async () => {
  const calls = [];
  const fakeStatus = {
    job_id: 'job-xyz-123',
    job_type: 'ingest',
    overall_status: 'running',
    status: 'running',
    progress: 55.0,
    description: 'Offloading files...',
  };
  const fakeCancel = { status: 'cancelled' };

  const restore = mockTauri(async (cmd, args) => {
    calls.push({ cmd, args });
    if (cmd === 'job_get_status') {
      if (args.jobId === 'missing-job') throw { kind: 'job_not_found' };
      if (args.jobId === 'legacy-job') throw new Error('Job not found');
      if (args.jobId === 'down-job') {
        throw {
          kind: 'backend_unavailable',
          detail: 'sidecar at http://127.0.0.1:8000/api/status/down-job unreachable: connection refused',
        };
      }
      return fakeStatus;
    }
    if (cmd === 'job_cancel') {
      if (args.jobId === 'ghost-job') {
        throw new Error(
          'BACKEND_UNAVAILABLE: job ghost-job is not tracked natively and the sidecar did not answer'
        );
      }
      return fakeCancel;
    }
    throw new Error(`Unexpected command ${cmd}`);
  });

  globalThis.fetch = async () => { throw new Error('Unexpected HTTP'); };

  try {
    // 1. GET /api/status/:job_id (Found)
    const resStatus = await apiFetch('/api/status/job-xyz-123');
    assert.equal(resStatus.status, 200);
    assert.deepEqual(await resStatus.json(), fakeStatus);
    assert.deepEqual(calls.at(-1), { cmd: 'job_get_status', args: { jobId: 'job-xyz-123' } });

    // 2. GET /api/status/:job_id (structured job_not_found -> 404)
    const resMissing = await apiFetch('/api/status/missing-job');
    assert.equal(resMissing.status, 404);
    assert.deepEqual(calls.at(-1), { cmd: 'job_get_status', args: { jobId: 'missing-job' } });

    // 2b. Legacy string error from older builds still maps to 404
    const resLegacy = await apiFetch('/api/status/legacy-job');
    assert.equal(resLegacy.status, 404);

    // 2c. Sidecar down (backend_unavailable -> 503, never 404)
    const resDown = await apiFetch('/api/status/down-job');
    assert.equal(resDown.status, 503);
    assert.match((await resDown.json()).detail, /unreachable/);

    // 3. POST /api/ingest/cancel/:job_id
    const resCancelIngest = await apiFetch('/api/ingest/cancel/job-xyz-123', { method: 'POST' });
    assert.equal(resCancelIngest.status, 200);
    const cancelIngestBody = await resCancelIngest.json();
    assert.equal(cancelIngestBody.status, 'Cancellation requested');
    assert.deepEqual(calls.at(-1), { cmd: 'job_cancel', args: { jobId: 'job-xyz-123' } });

    // 4. POST /api/transcode/cancel
    const resCancelTranscode = await apiFetch('/api/transcode/cancel', {
      method: 'POST',
      body: JSON.stringify({ job_id: 'job-xyz-123' }),
    });
    assert.equal(resCancelTranscode.status, 200);
    const cancelTranscodeBody = await resCancelTranscode.json();
    assert.equal(cancelTranscodeBody.status, 'cancelled');
    assert.deepEqual(calls.at(-1), { cmd: 'job_cancel', args: { jobId: 'job-xyz-123' } });

    // 5. Dead sidecar on cancel -> 503, not a fake 200
    const resCancelDown = await apiFetch('/api/ingest/cancel/ghost-job', { method: 'POST' });
    assert.equal(resCancelDown.status, 503);
    assert.match((await resCancelDown.json()).detail, /BACKEND_UNAVAILABLE/);
  } finally {
    restore();
  }
});


