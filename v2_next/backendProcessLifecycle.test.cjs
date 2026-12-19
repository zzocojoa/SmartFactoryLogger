'use strict';

const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const {
  createApplicationShutdownController,
  createBackendCloseoutGate,
  createBackendRestartController,
  createCloseoutVerifiedStop,
  createRendererShutdownController,
  isVerifiedGracefulShutdownResult,
  stopProcessTree,
} = require('./backendProcessLifecycle');

function createChild(pid = 1234) {
  const child = new EventEmitter();
  child.pid = pid;
  child.exitCode = null;
  child.signalCode = null;
  return child;
}

function createRendererHarness(timeoutMs = 1000) {
  const ipcMain = new EventEmitter();
  const contents = new EventEmitter();
  const sent = [];
  contents.isDestroyed = () => false;
  contents.isCrashed = () => false;
  contents.send = (channel, attemptId) => sent.push({ channel, attemptId });
  const window = { isDestroyed: () => false, webContents: contents };
  const controller = createRendererShutdownController({
    ipcMain, getMainWindow: () => window,
    isTrustedSender: (event) => event?.trusted === true,
    timeoutMs,
  });
  return { ipcMain, contents, sent, controller };
}

test('renderer preparation waits for a trusted matching acknowledgement and survives early document load', async () => {
  const { ipcMain, contents, sent, controller } = createRendererHarness();
  let completed = false;
  const pending = controller.prepare();
  assert.equal(controller.prepare(), pending);
  void pending.then(() => { completed = true; });
  await Promise.resolve();
  const attemptId = sent[0].attemptId;
  ipcMain.emit('sfl:renderer-shutdown-ready', { trusted: false }, { attemptId, ok: true });
  ipcMain.emit('sfl:renderer-shutdown-ready', { trusted: true }, { attemptId: 'stale', ok: true });
  await Promise.resolve();
  assert.equal(completed, false);
  contents.emit('dom-ready');
  assert.equal(sent.length, 2);
  assert.equal(sent[1].attemptId, attemptId);
  ipcMain.emit('sfl:renderer-shutdown-ready', { trusted: true }, { attemptId, ok: true });
  await pending;
  assert.equal(completed, true);
  assert.equal(ipcMain.listenerCount('sfl:renderer-shutdown-ready'), 0);
  assert.equal(contents.listenerCount('dom-ready'), 0);
});

test('renderer refusal and timeout preserve failure, release listeners, and allow a fresh attempt', async () => {
  const { ipcMain, contents, sent, controller } = createRendererHarness(20);
  const first = controller.prepare();
  await Promise.resolve();
  ipcMain.emit('sfl:renderer-shutdown-ready', { trusted: true }, { attemptId: sent[0].attemptId, ok: false });
  await assert.rejects(first, /could not drain/);
  assert.equal(controller.resume(), true);
  assert.equal(sent[1].channel, 'sfl:resume-after-shutdown-failure');
  const retry = controller.prepare();
  await Promise.resolve();
  assert.notEqual(sent[2].attemptId, sent[0].attemptId);
  await assert.rejects(retry, /timed out/);
  assert.equal(ipcMain.listenerCount('sfl:renderer-shutdown-ready'), 0);
  assert.equal(contents.listenerCount('destroyed'), 0);
});

test('a renderer destroyed during preparation cannot leave the shutdown waiting', async () => {
  const { contents, sent, controller } = createRendererHarness();
  const pending = controller.prepare();
  contents.emit('destroyed');
  await pending;
  assert.equal(sent.length, 0);
});

test('an already crashed renderer cannot acknowledge preparation but backend closeout is still required', async () => {
  const { contents, sent, controller } = createRendererHarness(20);
  contents.isCrashed = () => true;
  const gate = createBackendCloseoutGate();
  gate.markBackendStarted();
  let backendCalls = 0;
  let quitCalls = 0;
  const errors = [];
  const shutdown = createCloseoutVerifiedStop({ closeoutGate: gate, stopProcess: async () => {
    backendCalls += 1;
    return { stopped: true, reason: 'close', exitCode: backendCalls === 1 ? 2 : 0, forced: false };
  } });
  const application = createApplicationShutdownController({
    setQuitting: () => undefined,
    prepareShutdown: controller.prepare,
    shutdown: () => shutdown(createChild()),
    quitApplication: () => { quitCalls += 1; },
    onFailure: error => errors.push(error.message),
  });
  assert.equal(await application.beginShutdown(), false);
  assert.equal(backendCalls, 1);
  assert.equal(quitCalls, 0);
  assert.equal(gate.isCloseoutRequired(), true);
  assert.match(errors[0], /did not verify a graceful closeout/);
  assert.equal(await application.beginShutdown(), true);
  assert.equal(backendCalls, 2);
  assert.equal(quitCalls, 1);
  assert.equal(gate.isCloseoutRequired(), false);
  assert.deepEqual(sent, []);
  assert.equal(controller.resume(), false);
});

test('renderer process loss during preparation releases the wait without accepting a stale acknowledgement', async () => {
  const { ipcMain, contents, controller } = createRendererHarness(20);
  const pending = controller.prepare();
  await Promise.resolve();
  contents.isCrashed = () => true;
  contents.emit('render-process-gone', {}, { reason: 'crashed', exitCode: 1 });
  await pending;
  assert.equal(ipcMain.listenerCount('sfl:renderer-shutdown-ready'), 0);
  assert.equal(contents.listenerCount('render-process-gone'), 0);
  assert.equal(contents.listenerCount('destroyed'), 0);
  assert.equal(contents.listenerCount('dom-ready'), 0);
  contents.isCrashed = () => false;
  // A replacement renderer must perform its own handshake; do not cache the loss.
  await assert.rejects(controller.prepare(), /timed out/);
  assert.equal(contents.listenerCount('render-process-gone'), 0);
});

test('a renderer lost before the queued preparation send is not sent a new message', async () => {
  const { contents, sent, controller } = createRendererHarness(20);
  const pending = controller.prepare();
  contents.isCrashed = () => true;
  await pending;
  assert.deepEqual(sent, []);
  assert.equal(contents.listenerCount('render-process-gone'), 0);
});

test('native window close is held until application shutdown completes', async () => {
  let releaseShutdown;
  let shutdownCalls = 0;
  let quitCalls = 0;
  let quitting = false;
  const controller = createApplicationShutdownController({
    setQuitting: (value) => {
      quitting = value;
    },
    shutdown: async () => {
      shutdownCalls += 1;
      await new Promise((resolve) => {
        releaseShutdown = resolve;
      });
    },
    quitApplication: () => {
      quitCalls += 1;
    },
  });
  const firstEvent = {
    prevented: false,
    preventDefault() {
      this.prevented = true;
    },
  };

  assert.equal(controller.handleCloseRequest(firstEvent), true);
  assert.equal(firstEvent.prevented, true);
  assert.equal(quitting, true);
  assert.equal(shutdownCalls, 1);
  assert.equal(quitCalls, 0);

  const sharedShutdown = controller.beginShutdown();
  assert.equal(shutdownCalls, 1);
  releaseShutdown();
  assert.equal(await sharedShutdown, true);
  assert.equal(quitCalls, 1);

  const completedEvent = {
    prevented: false,
    preventDefault() {
      this.prevented = true;
    },
  };
  assert.equal(controller.handleCloseRequest(completedEvent), false);
  assert.equal(completedEvent.prevented, false);

  assert.equal(await controller.beginShutdown(), true);
  assert.equal(shutdownCalls, 1);
  assert.equal(quitCalls, 1);
  assert.equal(controller.isComplete(), true);
});

test('application shutdown controller rejects missing required dependencies', () => {
  const validOptions = {
    setQuitting: () => undefined,
    shutdown: async () => undefined,
    quitApplication: () => undefined,
  };

  for (const [name, value] of Object.entries(validOptions)) {
    assert.throws(
      () => createApplicationShutdownController({
        ...validOptions,
        [name]: undefined,
      }),
      new RegExp(`${name} must be a function`)
    );
  }
});

test('application shutdown controller rejects malformed close events', () => {
  let shutdownCalls = 0;
  const controller = createApplicationShutdownController({
    setQuitting: () => undefined,
    shutdown: async () => {
      shutdownCalls += 1;
    },
    quitApplication: () => undefined,
  });

  assert.throws(
    () => controller.handleCloseRequest(null),
    /close event must support preventDefault/
  );
  assert.throws(
    () => controller.handleCloseRequest({}),
    /close event must support preventDefault/
  );
  assert.equal(shutdownCalls, 0);
});

test('prepare failure keeps shutdown retryable and preserves operation order', async () => {
  const operations = [];
  let prepareAttempts = 0;
  const controller = createApplicationShutdownController({
    setQuitting: (value) => operations.push(`quitting:${value}`),
    prepareShutdown: () => {
      prepareAttempts += 1;
      operations.push(`prepare:${prepareAttempts}`);
      if (prepareAttempts === 1) {
        throw new Error('prepare failed');
      }
    },
    shutdown: async () => operations.push('shutdown'),
    quitApplication: () => operations.push('quit'),
    onFailure: (error) => operations.push(`failure:${error.message}`),
  });

  assert.equal(await controller.beginShutdown(), false);
  assert.equal(controller.isComplete(), false);
  assert.deepEqual(operations, [
    'quitting:true',
    'prepare:1',
    'quitting:false',
    'failure:prepare failed',
  ]);

  assert.equal(await controller.beginShutdown(), true);
  assert.equal(controller.isComplete(), true);
  assert.deepEqual(operations.slice(4), [
    'quitting:true',
    'prepare:2',
    'shutdown',
    'quit',
  ]);
});

test('backend shutdown waits for renderer preparation and keeps an async failure retryable', async () => {
  let finishPreparation;
  let shutdownCalls = 0;
  const failures = [];
  const controller = createApplicationShutdownController({
    setQuitting: () => undefined,
    prepareShutdown: () => new Promise((resolve, reject) => {
      finishPreparation = { resolve, reject };
    }),
    shutdown: async () => { shutdownCalls += 1; },
    quitApplication: () => undefined,
    onFailure: (error) => failures.push(error.message),
  });

  const firstAttempt = controller.beginShutdown();
  assert.equal(shutdownCalls, 0, 'Backend must remain running while renderer requests drain');
  finishPreparation.reject(new Error('renderer did not drain'));
  assert.equal(await firstAttempt, false);
  assert.equal(shutdownCalls, 0);
  assert.deepEqual(failures, ['renderer did not drain']);

  const retry = controller.beginShutdown();
  finishPreparation.resolve();
  assert.equal(await retry, true);
  assert.equal(shutdownCalls, 1);
});

test('quit failure resets completion and permits a retry', async () => {
  let quitAttempts = 0;
  let shutdownCalls = 0;
  const quittingStates = [];
  const failures = [];
  const controller = createApplicationShutdownController({
    setQuitting: (value) => quittingStates.push(value),
    shutdown: async () => {
      shutdownCalls += 1;
    },
    quitApplication: () => {
      quitAttempts += 1;
      if (quitAttempts === 1) {
        throw new Error('quit failed');
      }
    },
    onFailure: (error) => failures.push(error.message),
  });

  assert.equal(await controller.beginShutdown(), false);
  assert.equal(controller.isComplete(), false);
  assert.deepEqual(quittingStates, [true, false]);
  assert.deepEqual(failures, ['quit failed']);

  assert.equal(await controller.beginShutdown(), true);
  assert.equal(controller.isComplete(), true);
  assert.equal(shutdownCalls, 2);
  assert.equal(quitAttempts, 2);
  assert.deepEqual(quittingStates, [true, false, true]);
});

test('backend closeout gate accepts only verified graceful exits', () => {
  const gracefulClose = {
    stopped: true,
    reason: 'close',
    exitCode: 0,
    signalCode: null,
    forced: false,
  };
  const alreadyExitedCleanly = {
    stopped: true,
    reason: 'already_exited',
    exitCode: 0,
    signalCode: null,
    forced: false,
  };

  assert.equal(isVerifiedGracefulShutdownResult(gracefulClose), true);
  assert.equal(isVerifiedGracefulShutdownResult(alreadyExitedCleanly), true);
  for (const rejected of [
    { ...gracefulClose, stopped: false },
    { ...gracefulClose, forced: true },
    { ...gracefulClose, reason: 'forced_close', forced: true },
    { ...gracefulClose, reason: 'forced_exit_confirmed', forced: true },
    { ...gracefulClose, reason: 'missing_after_force' },
    { ...gracefulClose, exitCode: 2 },
    { ...gracefulClose, signalCode: 'SIGKILL' },
    null,
  ]) {
    assert.equal(isVerifiedGracefulShutdownResult(rejected), false);
  }
});

test('backend closeout gate blocks forced or missing-process shutdown bypasses', () => {
  const gate = createBackendCloseoutGate();
  assert.doesNotThrow(() => gate.assertCanExitWithoutProcess());

  gate.markBackendStarted();
  assert.equal(gate.isCloseoutRequired(), true);
  assert.throws(
    () => gate.assertCanExitWithoutProcess(),
    /before a graceful shutdown closeout was verified/
  );
  assert.throws(
    () => gate.acceptShutdownResult({
      stopped: true,
      reason: 'forced_close',
      exitCode: null,
      signalCode: 'SIGKILL',
      forced: true,
    }),
    /did not verify a graceful closeout/
  );
  assert.equal(gate.isCloseoutRequired(), true);
  assert.throws(
    () => gate.assertCanExitWithoutProcess(),
    /before a graceful shutdown closeout was verified/
  );

  const accepted = {
    stopped: true,
    reason: 'close',
    exitCode: 0,
    signalCode: null,
    forced: false,
  };
  assert.equal(gate.acceptShutdownResult(accepted), accepted);
  assert.equal(gate.isCloseoutRequired(), false);
  assert.doesNotThrow(() => gate.assertCanExitWithoutProcess());
});

test('verified stop rejects missing lifecycle dependencies', () => {
  const gate = createBackendCloseoutGate();

  assert.throws(
    () => createCloseoutVerifiedStop(),
    /stopProcess must be a function/
  );
  assert.throws(
    () => createCloseoutVerifiedStop({ closeoutGate: gate }),
    /stopProcess must be a function/
  );
  assert.throws(
    () => createCloseoutVerifiedStop({ stopProcess: async () => undefined }),
    /closeoutGate must accept shutdown results/
  );
});

test('verified stop accepts a graceful restart before concurrent shutdown exits', async () => {
  const previous = createChild();
  let current = previous;
  let quitting = false;
  let releaseStop;
  const gate = createBackendCloseoutGate();
  gate.markBackendStarted();
  const verifiedStop = createCloseoutVerifiedStop({
    closeoutGate: gate,
    stopProcess: async () => new Promise((resolve) => {
      releaseStop = () => resolve({
        stopped: true,
        reason: 'close',
        exitCode: 0,
        signalCode: null,
        forced: false,
      });
    }),
  });
  const restartController = createBackendRestartController({
    getProcess: () => current,
    setProcess: (child) => {
      current = child;
    },
    stopProcess: verifiedStop,
    startProcess: () => assert.fail('quitting must cancel the replacement'),
    isQuitting: () => quitting,
  });
  let quitCalls = 0;
  const shutdownController = createApplicationShutdownController({
    setQuitting: (value) => {
      quitting = value;
    },
    shutdown: async () => {
      await restartController.waitForActiveRestart();
      if (!current?.pid) {
        gate.assertCanExitWithoutProcess();
      }
    },
    quitApplication: () => {
      quitCalls += 1;
    },
  });

  const restart = restartController.restart();
  const shutdown = shutdownController.beginShutdown();
  releaseStop();

  assert.equal(await restart, false);
  assert.equal(await shutdown, true);
  assert.equal(current, null);
  assert.equal(gate.isCloseoutRequired(), false);
  assert.equal(quitCalls, 1);
});

test('Electron main wires native window close into the guarded shutdown path', () => {
  const mainText = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');

  assert.match(
    mainText,
    /mainWindow\.on\('close',\s*handleApplicationCloseRequest\)/
  );
  assert.match(
    mainText,
    /app\.on\('before-quit',\s*handleApplicationCloseRequest\)/
  );
  assert.match(mainText, /backendCloseoutGate\.markBackendStarted\(\)/);
  assert.match(
    mainText,
    /stopProcess:\s*stopBackendWithVerifiedCloseout/
  );
  assert.match(
    mainText,
    /backendCloseoutGate\.assertCanExitWithoutProcess\(\)/
  );
  assert.match(
    mainText,
    /await stopBackendWithVerifiedCloseout\(child\)/
  );
});

test('failed application shutdown keeps the window open and permits a retry', async () => {
  let attempts = 0;
  let quitCalls = 0;
  const quittingStates = [];
  const failures = [];
  const controller = createApplicationShutdownController({
    setQuitting: (value) => quittingStates.push(value),
    shutdown: async () => {
      attempts += 1;
      if (attempts === 1) {
        throw new Error('closeout failed');
      }
    },
    quitApplication: () => {
      quitCalls += 1;
    },
    onFailure: (error) => failures.push(error.message),
  });

  assert.equal(await controller.beginShutdown(), false);
  assert.deepEqual(quittingStates, [true, false]);
  assert.deepEqual(failures, ['closeout failed']);
  assert.equal(quitCalls, 0);

  assert.equal(await controller.beginShutdown(), true);
  assert.deepEqual(quittingStates, [true, false, true]);
  assert.equal(attempts, 2);
  assert.equal(quitCalls, 1);
});

test('graceful termination resolves only after the child close event', async () => {
  const child = createChild();
  let gracefulRequests = 0;
  const phases = [];
  const resultPromise = stopProcessTree(child, {
    killTree: () => assert.fail('force kill must not run after graceful close'),
    requestGracefulStop: async () => {
      gracefulRequests += 1;
    },
    graceMs: 50,
    forceCloseMs: 50,
    onPhase: (phase) => phases.push(phase),
  });
  await Promise.resolve();
  child.exitCode = 0;
  child.emit('close', 0);
  assert.deepEqual(await resultPromise, {
    stopped: true,
    reason: 'close',
    exitCode: 0,
    signalCode: null,
    forced: false,
  });
  assert.equal(gracefulRequests, 1);
  assert.deepEqual(phases.slice(0, 3), [
    'lifecycle-armed-start',
    'lifecycle-armed-complete',
    'graceful-request-queued',
  ]);
  assert.ok(phases.includes('graceful-request-call-start'));
  assert.ok(phases.includes('graceful-request-call-returned'));
  assert.ok(phases.includes('child-close-observed'));
  assert.ok(phases.includes('settle-success'));
});

function createShutdownTimers() {
  const pending = new Set();
  return {
    pending,
    setTimer(callback, delay) {
      const timer = { callback, delay };
      pending.add(timer);
      return timer;
    },
    clearTimer(timer) {
      pending.delete(timer);
    },
    fire(delay) {
      const timer = [...pending].find((entry) => entry.delay === delay);
      assert.ok(timer, `Missing timer for ${delay}ms`);
      pending.delete(timer);
      timer.callback();
    },
  };
}

test('a scheduled retry is discarded when the child exits', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let requests = 0;
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('Child exit must cancel force and retry'),
    requestGracefulStop: () => {
      requests += 1;
      throw Object.assign(new Error('not listening'), { code: 'ECONNREFUSED' });
    },
  });
  await Promise.resolve();
  assert.equal(timers.pending.size, 2);
  child.exitCode = 0;
  child.emit('close', 0, null);
  assert.equal((await stopping).reason, 'close');
  assert.equal(requests, 1);
  assert.equal(timers.pending.size, 0);
});

test('repeated connection refusals exhaust retries without killing the child', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let requests = 0;
  const stopping = stopProcessTree(child, {
    ...timers,
    graceMs: 390_000,
    killTree: () => assert.fail('A refused connection must not authorize a force kill'),
    requestGracefulStop: async () => {
      requests += 1;
      throw Object.assign(new Error('not listening'), { code: 'ECONNREFUSED' });
    },
  });
  const failed = assert.rejects(stopping, /shutdown connection could not be established/);
  for (let retry = 0; retry < 30; retry += 1) {
    await new Promise((resolve) => setImmediate(resolve));
    timers.fire(1_000);
  }
  await failed;
  assert.equal(requests, 31);
  assert.equal(timers.pending.size, 0);
  assert.equal(child.listenerCount('close'), 0);
});

test('a deadline during a connection retry rejects without forcing the process', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let acceptRetry;
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('A not-yet-accepted retry must not authorize forced termination'),
    requestGracefulStop: () => {
      if (acceptRetry === undefined) {
        return new Promise((resolve, reject) => {
          acceptRetry = resolve;
          reject(Object.assign(new Error('not listening'), { code: 'ECONNREFUSED' }));
        });
      }
      return new Promise((resolve) => { acceptRetry = resolve; });
    },
  });
  const failed = assert.rejects(stopping, /delivery is unconfirmed/);
  await new Promise((resolve) => setImmediate(resolve));
  timers.fire(1_000);
  timers.fire(5_000);
  await failed;
  acceptRetry();
  await Promise.resolve();
  assert.equal(timers.pending.size, 0);
  assert.equal(child.listenerCount('close'), 0);
});

test('ambiguous shutdown timeouts exhaust three retries and await close without forcing', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let calls = 0;
  const stopping = stopProcessTree(child, {
    ...timers,
    graceMs: 390_000,
    killTree: () => assert.fail('Unconfirmed delivery cannot force termination'),
    requestGracefulStop: async () => {
      calls += 1;
      throw Object.assign(new Error('no response'), {code:'SFL_SHUTDOWN_TIMEOUT'});
    },
  });
  const failure = assert.rejects(stopping, /delivery is unconfirmed/);
  for (let retry = 0; retry < 3; retry += 1) {
    await new Promise(resolve => setImmediate(resolve));
    timers.fire(1000);
  }
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls, 4);
  assert.equal(timers.pending.size, 1);
  timers.fire(390_000);
  await failure;
  assert.equal(timers.pending.size, 0);
});

test('an in-flight initial shutdown cannot be force terminated at the deadline', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let finish;
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('Pending delivery cannot force termination'),
    requestGracefulStop: () => new Promise(resolve => { finish = resolve; }),
  });
  const failure = assert.rejects(stopping, /delivery is unconfirmed/);
  await Promise.resolve();
  timers.fire(5000);
  await failure;
  finish();
  await Promise.resolve();
  assert.equal(timers.pending.size, 0);
});

test('a close during an ambiguous retry wait cancels any later request', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let calls = 0;
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('Completed close must not force'),
    requestGracefulStop: async () => {
      calls += 1;
      throw Object.assign(new Error('reply lost'), {code:'SFL_SHUTDOWN_TIMEOUT'});
    },
  });
  await new Promise(resolve => setImmediate(resolve));
  child.exitCode = 0;
  child.emit('close', 0, null);
  assert.equal((await stopping).reason, 'close');
  assert.equal(calls, 1);
  assert.equal(timers.pending.size, 0);
});

test('a refusal after a lost shutdown reply cannot authorize force or premature failure', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  let calls = 0;
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('Earlier delivery remains uncertain'),
    requestGracefulStop: async () => {
      calls += 1;
      throw Object.assign(new Error('failed'), {code:calls === 1 ? 'SFL_SHUTDOWN_TIMEOUT' : 'ECONNREFUSED'});
    },
  });
  const failure = assert.rejects(stopping, /delivery is unconfirmed/);
  await new Promise(resolve => setImmediate(resolve));
  timers.fire(1000);
  await new Promise(resolve => setImmediate(resolve));
  timers.fire(5000);
  await failure;
  assert.equal(calls, 2);
  assert.equal(timers.pending.size, 0);
});

test('a changed shutdown generation fails safely without a retry or force', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('A changed generation must be left untouched'),
    requestGracefulStop: async () => {
      throw Object.assign(new Error('generation changed'), {code:'SFL_SHUTDOWN_TARGET_CHANGED'});
    },
  });
  await assert.rejects(stopping, /generation changed/);
  assert.equal(timers.pending.size, 0);
});

test('an observed process exit without close evidence cannot trigger a force kill', async () => {
  const child = createChild();
  const timers = createShutdownTimers();
  const stopping = stopProcessTree(child, {
    ...timers,
    killTree: () => assert.fail('The exited process no longer owns the PID'),
    requestGracefulStop: () => undefined,
  });
  const failed = assert.rejects(stopping, /without completing process close/);
  await Promise.resolve();
  child.exitCode = 0;
  timers.fire(5_000);
  await failed;
  assert.equal(timers.pending.size, 0);
});

test('graceful non-zero backend exit rejects clean shutdown', async () => {
  const child = createChild();
  const resultPromise = stopProcessTree(child, {
    killTree: () => assert.fail('force kill must not run after backend close'),
    requestGracefulStop: async () => undefined,
    graceMs: 50,
    forceCloseMs: 50,
  });
  child.exitCode = 2;
  child.emit('close', 2, null);
  await assert.rejects(resultPromise, /code=2/);
});

test('pre-exited non-zero backend rejects clean shutdown before close is observed', async () => {
  const child = createChild();
  child.exitCode = 2;

  await assert.rejects(
    stopProcessTree(child, {
      killTree: () => assert.fail('force kill must not run for a pre-exited backend'),
      requestGracefulStop: async () => assert.fail('graceful stop must not run for a pre-exited backend'),
    }),
    /code=2/
  );
});

test('pre-exited zero backend remains an idempotent clean stop', async () => {
  const child = createChild();
  child.exitCode = 0;

  assert.deepEqual(
    await stopProcessTree(child, {
      killTree: () => assert.fail('force kill must not run for a pre-exited backend'),
      requestGracefulStop: async () => assert.fail('graceful stop must not run for a pre-exited backend'),
    }),
    {
      stopped: true,
      reason: 'already_exited',
      exitCode: 0,
      signalCode: null,
      forced: false,
    }
  );
});

test('graceful request failure escalates to SIGKILL and still waits for close', async () => {
  const child = createChild();
  const signals = [];
  const resultPromise = stopProcessTree(child, {
    killTree: (_pid, signal, callback) => {
      signals.push(signal);
      callback(null);
      setImmediate(() => {
        child.signalCode = 'SIGKILL';
        child.emit('close', null, 'SIGKILL');
      });
    },
    requestGracefulStop: async () => {
      throw new Error('backend endpoint unavailable');
    },
    graceMs: 5,
    forceCloseMs: 50,
  });
  assert.deepEqual(await resultPromise, {
    stopped: true,
    reason: 'forced_close',
    exitCode: null,
    signalCode: 'SIGKILL',
    forced: true,
  });
  assert.deepEqual(signals, ['SIGKILL']);
});

test('synchronous graceful request errors stay inside the lifecycle until forced close', async () => {
  const child = createChild();
  const logs = [];
  let outerSettled = false;
  const resultPromise = stopProcessTree(child, {
    killTree: (_pid, signal, callback) => {
      assert.equal(signal, 'SIGKILL');
      callback(null);
      setImmediate(() => {
        child.signalCode = 'SIGKILL';
        child.emit('close', null, 'SIGKILL');
      });
    },
    requestGracefulStop: () => {
      throw new ReferenceError('http is not defined');
    },
    log: (message) => logs.push(message),
    graceMs: 20,
    forceCloseMs: 50,
  });
  resultPromise.then(
    () => {
      outerSettled = true;
    },
    () => {
      outerSettled = true;
    }
  );

  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(outerSettled, false);
  assert.deepEqual(await resultPromise, {
    stopped: true,
    reason: 'forced_close',
    exitCode: null,
    signalCode: 'SIGKILL',
    forced: true,
  });
  assert.equal(
    logs.some((message) => message.includes('http is not defined')),
    true
  );
});

test('forced termination errors reject instead of permitting replacement', async () => {
  const child = createChild();
  await assert.rejects(
    stopProcessTree(child, {
      killTree: (_pid, _signal, callback) => callback(new Error('forced access denied')),
      requestGracefulStop: async () => {
        throw new Error('backend endpoint unavailable');
      },
      graceMs: 5,
      forceCloseMs: 5,
    }),
    /forced stop failed/
  );
});

test('a confirmed missing process is a successful idempotent stop', async () => {
  const child = createChild();
  const error = new Error('no such process');
  error.code = 'ESRCH';
  const result = await stopProcessTree(child, {
    killTree: (_pid, _signal, callback) => callback(error),
    requestGracefulStop: async () => undefined,
    graceMs: 5,
  });
  assert.deepEqual(result, { stopped: true, reason: 'missing_after_force' });
});

test('successful SIGKILL callback without process close is rejected', async () => {
  const child = createChild();
  await assert.rejects(
    stopProcessTree(child, {
      killTree: (_pid, _signal, callback) => callback(null),
      requestGracefulStop: async () => undefined,
      graceMs: 5,
      forceCloseMs: 5,
    }),
    /did not close/
  );
});

test('concurrent retry requests share one stop and one replacement spawn', async () => {
  const previous = createChild();
  const replacement = createChild(4321);
  let current = previous;
  let releaseStop;
  let stopCount = 0;
  let startCount = 0;
  const controller = createBackendRestartController({
    getProcess: () => current,
    setProcess: (value) => {
      current = value;
    },
    stopProcess: async () => {
      stopCount += 1;
      await new Promise((resolve) => {
        releaseStop = resolve;
      });
    },
    startProcess: () => {
      startCount += 1;
      current = replacement;
      return replacement;
    },
  });

  const first = controller.restart();
  const second = controller.restart();
  assert.equal(first, second);
  releaseStop();
  assert.equal(await first, true);
  assert.equal(stopCount, 1);
  assert.equal(startCount, 1);
  assert.equal(current, replacement);
});

test('failed non-zero closeout cannot be bypassed by a second restart', async () => {
  const previous = createChild();
  let current = previous;
  let startCount = 0;
  const gate = createBackendCloseoutGate();
  gate.markBackendStarted();
  const controller = createBackendRestartController({
    getProcess: () => current,
    setProcess: (value) => {
      current = value;
    },
    stopProcess: async () => {
      current = null;
      throw new Error('Backend exited with code 2.');
    },
    beforeRestart: () => gate.assertCanExitWithoutProcess(),
    startProcess: () => {
      startCount += 1;
      return createChild(4321);
    },
  });

  await assert.rejects(controller.restart(), /code 2/);
  assert.equal(current, null);
  assert.equal(gate.isCloseoutRequired(), true);
  await assert.rejects(
    controller.restart(),
    /before a graceful shutdown closeout was verified/
  );
  assert.equal(startCount, 0);
});

test('quitting during an active stop aborts the replacement spawn', async () => {
  const previous = createChild();
  let current = previous;
  let quitting = false;
  let releaseStop;
  let startCount = 0;
  const controller = createBackendRestartController({
    getProcess: () => current,
    setProcess: (value) => {
      current = value;
    },
    stopProcess: async () => new Promise((resolve) => {
      releaseStop = resolve;
    }),
    startProcess: () => {
      startCount += 1;
      return createChild(4321);
    },
    isQuitting: () => quitting,
  });

  const restarting = controller.restart();
  quitting = true;
  releaseStop();
  assert.equal(await restarting, false);
  assert.equal(startCount, 0);
  assert.equal(current, null);
});
