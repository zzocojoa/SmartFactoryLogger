'use strict';

const { randomUUID } = require('node:crypto');

const GRACEFUL_CONNECT_RETRY_MS = 1_000;
const GRACEFUL_CONNECT_RETRY_LIMIT = 30;
const GRACEFUL_TIMEOUT_RETRY_LIMIT = 3;

function isProcessMissingError(error) {
  if (!error) {
    return false;
  }
  const code = typeof error.code === 'string' ? error.code.toUpperCase() : '';
  const message = String(error.message ?? error).toLowerCase();
  return (
    code === 'ESRCH' ||
    message.includes('no running instance') ||
    message.includes('not found') ||
    message.includes('no such process')
  );
}

function hasProcessExited(child) {
  return child.exitCode !== null && child.exitCode !== undefined ||
    child.signalCode !== null && child.signalCode !== undefined;
}

function stopProcessTree(child, options) {
  if (!child?.pid) {
    return Promise.resolve({ stopped: true, reason: 'already_exited' });
  }

  if (hasProcessExited(child)) {
    const exitCode = child.exitCode ?? null;
    const signalCode = child.signalCode ?? null;
    if (exitCode === 0 && signalCode === null) {
      return Promise.resolve({
        stopped: true,
        reason: 'already_exited',
        exitCode,
        signalCode,
        forced: false,
      });
    }
    const error = new Error(
      `Backend exited before shutdown completed (code=${exitCode}, signal=${signalCode}).`
    );
    error.exitCode = exitCode;
    error.signalCode = signalCode;
    return Promise.reject(error);
  }

  const {
    killTree,
    requestGracefulStop,
    log = () => undefined,
    graceMs = 5_000,
    forceCloseMs = 5_000,
    setTimer = setTimeout,
    clearTimer = clearTimeout,
    onPhase = () => undefined,
  } = options;

  const notifyPhase = (phase, details = {}) => {
    try {
      onPhase(phase, details);
    } catch (_error) {
      // Diagnostic instrumentation must never alter shutdown semantics.
    }
  };

  if (typeof killTree !== 'function') {
    return Promise.reject(new TypeError('killTree must be a function.'));
  }

  return new Promise((resolve, reject) => {
    let settled = false;
    let forcing = false;
    let graceTimer = null;
    let forceCloseTimer = null;
    let gracefulRetryTimer = null;
    let connectionRefused = false;
    let deliveryUncertain = false;
    let requestPending = false;
    let connectionRetries = 0;
    let timeoutRetries = 0;

    const cleanup = () => {
      if (graceTimer !== null) {
        clearTimer(graceTimer);
      }
      if (forceCloseTimer !== null) {
        clearTimer(forceCloseTimer);
      }
      if (gracefulRetryTimer !== null) {
        clearTimer(gracefulRetryTimer);
      }
      child.removeListener('close', onClose);
    };

    const finish = (reason, details = {}) => {
      if (settled) {
        return;
      }
      settled = true;
      notifyPhase('settle-success', { reason, ...details });
      cleanup();
      resolve({ stopped: true, reason, ...details });
    };

    const fail = (error) => {
      if (settled) {
        return;
      }
      settled = true;
      notifyPhase('settle-failure', {
        error_name: error?.name ?? 'Error',
        error_message: String(error?.message ?? error),
      });
      cleanup();
      reject(error);
    };

    function onClose(exitCode, signalCode) {
      notifyPhase('child-close-observed', {
        exit_code: exitCode ?? null,
        signal_code: signalCode ?? null,
        forcing,
      });
      if (forcing) {
        finish('forced_close', {
          exitCode: exitCode ?? null,
          signalCode: signalCode ?? null,
          forced: true,
        });
        return;
      }
      if (exitCode === 0 && !signalCode) {
        finish('close', {
          exitCode: 0,
          signalCode: null,
          forced: false,
        });
        return;
      }
      const error = new Error(
        `Backend PID ${child.pid} exited during graceful shutdown ` +
        `(code=${exitCode ?? 'null'}, signal=${signalCode ?? 'null'}).`
      );
      error.exitCode = exitCode ?? null;
      error.signalCode = signalCode ?? null;
      fail(error);
    }

    const forceStop = () => {
      if (settled || forcing) {
        return;
      }
      if (hasProcessExited(child)) {
        fail(new Error('Backend exit was recorded without completing process close.'));
        return;
      }
      if (deliveryUncertain || requestPending) {
        fail(new Error('Backend shutdown delivery is unconfirmed at the deadline.'));
        return;
      }
      if (connectionRefused) {
        fail(new Error('Backend shutdown connection was not established before the deadline.'));
        return;
      }
      forcing = true;
      notifyPhase('force-stop-start', { pid: child.pid });
      log(`Backend graceful stop timed out for PID ${child.pid}; forcing termination.`);
      killTree(child.pid, 'SIGKILL', (error) => {
        if (settled) {
          return;
        }
        if (error) {
          if (isProcessMissingError(error)) {
            finish('missing_after_force');
            return;
          }
          fail(new Error(`Backend forced stop failed for PID ${child.pid}: ${error.message}`));
          return;
        }
        if (hasProcessExited(child)) {
          finish('forced_exit_confirmed', {
            exitCode: child.exitCode ?? null,
            signalCode: child.signalCode ?? null,
            forced: true,
          });
          return;
        }
        forceCloseTimer = setTimer(() => {
          fail(new Error(`Backend PID ${child.pid} did not close after forced termination.`));
        }, forceCloseMs);
      });
    };

    const requestShutdown = async () => {
      if (settled || forcing || hasProcessExited(child)) {
        return;
      }
      requestPending = true;
      try {
        notifyPhase('graceful-request-call-start', { pid: child.pid });
        const request = requestGracefulStop();
        notifyPhase('graceful-request-call-returned', { pid: child.pid });
        await request;
        requestPending = false;
        if (settled || forcing || hasProcessExited(child)) {
          return;
        }
        connectionRefused = false;
        deliveryUncertain = false;
        notifyPhase('graceful-request-resolved', { pid: child.pid });
      } catch (error) {
        requestPending = false;
        if (settled || forcing || hasProcessExited(child)) {
          return;
        }
        const message = error instanceof Error ? error.message : String(error);
        notifyPhase('graceful-request-rejected', {
          pid: child.pid,
          error_name: error?.name ?? 'Error',
          error_message: message,
        });
        if (error?.code === 'SFL_SHUTDOWN_TARGET_CHANGED') {
          fail(error);
          return;
        }
        // The control endpoint schedules at most one active shutdown for the
        // authenticated backend generation. A timeout may have lost its reply.
        let retryPhase;
        let retryCount;
        if (error?.code === 'ECONNREFUSED') {
          connectionRefused = true;
          if (connectionRetries < GRACEFUL_CONNECT_RETRY_LIMIT) {
            retryPhase = 'graceful-connect-retry';
            retryCount = ++connectionRetries;
          }
        } else if (error?.code === 'SFL_SHUTDOWN_TIMEOUT') {
          deliveryUncertain = true;
          if (timeoutRetries < GRACEFUL_TIMEOUT_RETRY_LIMIT) {
            retryPhase = 'graceful-timeout-retry';
            retryCount = ++timeoutRetries;
          }
        }
        if (retryPhase) {
          notifyPhase(retryPhase, { pid: child.pid, retry: retryCount });
          gracefulRetryTimer = setTimer(() => {
            gracefulRetryTimer = null;
            void requestShutdown();
          }, GRACEFUL_CONNECT_RETRY_MS);
          return;
        }
        log(`Backend graceful shutdown request failed for PID ${child.pid}: ${message}`);
        // A refusal after a timeout cannot rule out an earlier accepted request.
        // Keep waiting for its close receipt; never force-kill on this uncertainty.
        if (connectionRefused && !deliveryUncertain) {
          fail(new Error(`Backend shutdown connection could not be established: ${message}`, { cause: error }));
        }
      }
    };

    notifyPhase('lifecycle-armed-start', { pid: child.pid, grace_ms: graceMs });
    child.once('close', onClose);
    graceTimer = setTimer(forceStop, graceMs);
    notifyPhase('lifecycle-armed-complete', { pid: child.pid, grace_ms: graceMs });
    if (typeof requestGracefulStop === 'function') {
      notifyPhase('graceful-request-queued', { pid: child.pid });
      queueMicrotask(() => { void requestShutdown(); });
    }
  });
}

function isVerifiedGracefulShutdownResult(result) {
  return Boolean(
    result?.stopped === true &&
    result.forced !== true &&
    (result.reason === 'close' || result.reason === 'already_exited') &&
    result.exitCode === 0 &&
    (result.signalCode === null || result.signalCode === undefined)
  );
}

function createBackendCloseoutGate() {
  let closeoutRequired = false;

  return {
    markBackendStarted() {
      closeoutRequired = true;
    },
    assertCanExitWithoutProcess() {
      if (closeoutRequired) {
        throw new Error(
          'Backend process exited before a graceful shutdown closeout was verified.'
        );
      }
    },
    acceptShutdownResult(result) {
      if (!isVerifiedGracefulShutdownResult(result)) {
        const reason = String(result?.reason ?? 'unknown');
        throw new Error(
          `Backend shutdown did not verify a graceful closeout (reason=${reason}).`
        );
      }
      closeoutRequired = false;
      return result;
    },
    isCloseoutRequired() {
      return closeoutRequired;
    },
  };
}

function createCloseoutVerifiedStop(options = {}) {
  const { stopProcess, closeoutGate } = options;
  if (typeof stopProcess !== 'function') {
    throw new TypeError('stopProcess must be a function.');
  }
  if (!closeoutGate || typeof closeoutGate.acceptShutdownResult !== 'function') {
    throw new TypeError('closeoutGate must accept shutdown results.');
  }

  return async (child) => {
    const result = await stopProcess(child);
    closeoutGate.acceptShutdownResult(result);
    return result;
  };
}

function createApplicationShutdownController(options) {
  const {
    setQuitting,
    prepareShutdown = () => undefined,
    shutdown,
    quitApplication,
    onFailure = () => undefined,
  } = options;

  if (typeof setQuitting !== 'function') {
    throw new TypeError('setQuitting must be a function.');
  }
  if (typeof shutdown !== 'function') {
    throw new TypeError('shutdown must be a function.');
  }
  if (typeof quitApplication !== 'function') {
    throw new TypeError('quitApplication must be a function.');
  }

  let activeShutdown = null;
  let shutdownComplete = false;

  const beginShutdown = () => {
    if (shutdownComplete) {
      return Promise.resolve(true);
    }
    if (activeShutdown) {
      return activeShutdown;
    }

    setQuitting(true);
    const shutdownAttempt = (async () => {
      try {
        const preparation = prepareShutdown();
        if (preparation && typeof preparation.then === 'function') {
          await preparation;
        }
        await shutdown();
        shutdownComplete = true;
        quitApplication();
        return true;
      } catch (error) {
        shutdownComplete = false;
        setQuitting(false);
        onFailure(error);
        return false;
      }
    })();
    activeShutdown = shutdownAttempt;
    const releaseFailedAttempt = () => {
      if (!shutdownComplete && activeShutdown === shutdownAttempt) {
        activeShutdown = null;
      }
    };
    void shutdownAttempt.then(releaseFailedAttempt, releaseFailedAttempt);
    return shutdownAttempt;
  };

  const handleCloseRequest = (event) => {
    if (shutdownComplete) {
      return false;
    }
    if (!event || typeof event.preventDefault !== 'function') {
      throw new TypeError('close event must support preventDefault.');
    }
    event.preventDefault();
    void beginShutdown();
    return true;
  };

  return {
    beginShutdown,
    handleCloseRequest,
    isComplete: () => shutdownComplete,
  };
}

function createBackendRestartController(options) {
  const {
    getProcess,
    setProcess,
    stopProcess,
    startProcess,
    beforeRestart = () => undefined,
    isQuitting = () => false,
  } = options;
  let activeRestart = null;

  const restart = () => {
    if (activeRestart) {
      return activeRestart;
    }

    activeRestart = (async () => {
      if (isQuitting()) {
        return false;
      }
      const previousProcess = getProcess();
      if (previousProcess) {
        await stopProcess(previousProcess);
      }
      if (getProcess() === previousProcess) {
        setProcess(null);
      }
      if (isQuitting()) {
        return false;
      }

      await beforeRestart();
      if (isQuitting()) {
        return false;
      }
      return Boolean(startProcess());
    })().finally(() => {
      activeRestart = null;
    });
    return activeRestart;
  };

  return {
    restart,
    waitForActiveRestart: () => activeRestart ?? Promise.resolve(false),
  };
}

function createRendererShutdownController({
  ipcMain,
  getMainWindow,
  isTrustedSender,
  timeoutMs = 15_000,
}) {
  let active = null;
  const readyChannel = 'sfl:renderer-shutdown-ready';

  const prepare = () => {
    if (active) return active.promise;
    const window = getMainWindow();
    const contents = window?.webContents;
    if (!window || window.isDestroyed() || !contents || contents.isDestroyed()) {
      return Promise.resolve();
    }
    // A crashed renderer leaves its WebContents alive but cannot acknowledge IPC.
    // Only skip that handshake; the application's backend closeout still runs.
    if (contents.isCrashed()) return Promise.resolve();
    const attemptId = randomUUID();
    let settled = false;
    const promise = new Promise((resolve, reject) => {
      const finish = (error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        ipcMain.removeListener(readyChannel, onReady);
        contents.removeListener('dom-ready', sendPreparation);
        contents.removeListener('destroyed', onDestroyed);
        contents.removeListener('render-process-gone', onDestroyed);
        active = null;
        if (error) reject(error);
        else resolve();
      };
      const onReady = (event, result) => {
        if (getMainWindow() !== window || !isTrustedSender(event) || result?.attemptId !== attemptId) return;
        if (result.ok === true) finish();
        else finish(new Error('Renderer image requests could not drain before shutdown.'));
      };
      const sendPreparation = () => {
        if (settled) return;
        if (contents.isCrashed()) { finish(); return; }
        try { contents.send('sfl:prepare-shutdown', attemptId); }
        catch (error) { finish(error); }
      };
      const onDestroyed = () => finish();
      const timer = setTimeout(() => finish(new Error('Renderer shutdown preparation timed out.')), timeoutMs);
      ipcMain.on(readyChannel, onReady);
      contents.on('dom-ready', sendPreparation);
      contents.once('destroyed', onDestroyed);
      contents.once('render-process-gone', onDestroyed);
      // Send after active is assigned, including when a test/renderer answers immediately.
      queueMicrotask(sendPreparation);
    });
    active = { promise };
    return promise;
  };

  const resume = () => {
    const window = getMainWindow();
    const contents = window?.webContents;
    if (window && !window.isDestroyed() && contents && !contents.isDestroyed()) {
      if (contents.isCrashed()) return false;
      try { contents.send('sfl:resume-after-shutdown-failure'); }
      catch (_error) { return false; }
    }
    return true;
  };
  return { prepare, resume };
}

module.exports = {
  createApplicationShutdownController,
  createBackendCloseoutGate,
  createBackendRestartController,
  createCloseoutVerifiedStop,
  createRendererShutdownController,
  hasProcessExited,
  isProcessMissingError,
  isVerifiedGracefulShutdownResult,
  stopProcessTree,
};
