"use strict";

(() => {
  function bytesToBase64(bytes) {
    let binary = "";
    const step = 0x8000;
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode(...bytes.subarray(i, i + step));
    }
    return btoa(binary);
  }

  function base64ToBytes(value) {
    const raw = atob(value);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes;
  }

  class BufferedPlayer {
    constructor() { this.chunks = []; this.audio = null; this.url = ""; }
    enqueue(bytes) { if (bytes && bytes.length) this.chunks.push(bytes.slice()); }
    async finish() {
      if (!this.chunks.length) return;
      // 不支持 MediaSource 时只能先收齐整段 Ogg，再一次性播放。
      const blob = new Blob(this.chunks, { type: "audio/ogg; codecs=opus" });
      this.chunks = [];
      if (this.url) URL.revokeObjectURL(this.url);
      this.url = URL.createObjectURL(blob);
      this.audio = new Audio(this.url);
      await this.audio.play().catch(() => { this.audio = null; });
    }
    busy() { return this.chunks.length > 0 || !!(this.audio && !this.audio.ended); }
    playing() { return !!(this.audio && !this.audio.paused && !this.audio.ended); }
    async stop() {
      if (this.audio) { this.audio.pause(); this.audio.removeAttribute("src"); this.audio.load(); this.audio = null; }
      if (this.url) { URL.revokeObjectURL(this.url); this.url = ""; }
      this.chunks = [];
    }
  }

  class MediaSourcePlayer {
    static supported() {
      const Source = window.MediaSource || window.ManagedMediaSource;
      return !!Source && Source.isTypeSupported && Source.isTypeSupported("audio/ogg; codecs=opus");
    }
    constructor() {
      this.chunks = [];
      this.ensurePromise = null;
      this.objectUrl = "";
      this.stopped = false;
    }
    ensure() {
      if (this.ensurePromise) return this.ensurePromise;
      const Source = window.MediaSource || window.ManagedMediaSource;
      const source = this.mediaSource = new Source();
      this.audio = new Audio();
      this.ensurePromise = new Promise((resolve, reject) => {
        this.cancelOpen = resolve;
        source.addEventListener("sourceopen", () => {
          if (this.stopped) return resolve();
          try {
            this.sourceBuffer = source.addSourceBuffer("audio/ogg; codecs=opus");
            this.sourceBuffer.addEventListener("updateend", () => this.pump());
            this.audio.play().catch(() => {});
            resolve();
          } catch (err) { reject(err); }
        }, {once: true});
      });
      this.objectUrl = URL.createObjectURL(source);
      this.audio.src = this.objectUrl;
      return this.ensurePromise;
    }
    async enqueue(bytes) {
      if (this.stopped || !bytes?.length) return;
      this.chunks.push(bytes.slice());
      await this.ensure();
      if (!this.stopped) this.pump();
    }
    pump() {
      if (!this.sourceBuffer || this.sourceBuffer.updating || !this.chunks.length) return;
      try { this.sourceBuffer.appendBuffer(this.chunks.shift()); } catch (_) {}
    }
    async finish() { this.pump(); }
    playing() { return !!(this.audio && !this.audio.paused && !this.audio.ended && this.audio.currentTime > 0); }
    busy() {
      if (this.chunks.length || (this.sourceBuffer && this.sourceBuffer.updating)) return true;
      const audio = this.audio;
      if (!audio || audio.paused || !audio.buffered.length) return false;
      // 上游 done 只表示生成结束；浏览器缓冲区还有尾音时仍视为正在播放。
      return audio.buffered.end(audio.buffered.length - 1) - audio.currentTime > 0.05;
    }
    async stop() {
      this.stopped = true;
      this.cancelOpen?.();
      try { if (this.mediaSource && this.mediaSource.readyState === "open") this.mediaSource.endOfStream(); } catch (_) {}
      if (this.audio) { this.audio.pause(); this.audio.removeAttribute("src"); this.audio.load(); this.audio = null; }
      if (this.objectUrl) URL.revokeObjectURL(this.objectUrl);
      this.objectUrl = ""; this.sourceBuffer = null;
      this.chunks = [];
    }
  }

  function createAudioController({ elements, getSessionId, apiBase, onUplinkError, onUserVoice, shouldRecord, onRecordingError, setHeroState, setCallBubble, showCallPage }) {
    // 16 kHz、单声道、16 位 PCM：每帧 320 个采样点，即 640 字节 / 20 ms。
    const inputFrameBytes = 640;
    const frameMs = 20;
    let mediaStream = null;
    let recorderContext = null;
    let recorderNode = null;
    let recorderSource = null;
    let recording = false;
    let captureGeneration = 0;
    let paused = false;
    let reconnecting = false;
    let muted = false;
    let frameTimer = null;
    let frameChunks = [];
    let frameBytes = 0;
    let uplinkSocket = null;
    let uplinkSessionId = "";
    let uplinkFailureReported = false;
    let controlSequence = 0;
    const pendingControls = new Map();
    let player = null;
    let capture = null;

    function startLocalCapture(stream, sid) {
      if (!shouldRecord?.()) return;
      const mime = "audio/webm;codecs=opus";
      if (!window.MediaRecorder?.isTypeSupported(mime)) {
        onRecordingError("当前浏览器不能录制 WebM/Opus，本场语音通话可继续。");
        return;
      }
      try {
        const recorder = new MediaRecorder(stream, {mimeType: mime, audioBitsPerSecond: 48000});
        const chunks = [];
        let size = 0, failed = false;
        const finished = new Promise(resolve => {
          recorder.ondataavailable = e => {
            size += e.data.size;
            if (size > 32 * 1024 * 1024 && !failed) {
              failed = true;
              chunks.length = 0;
              onRecordingError("本场录音超过 32 MB，已停止保存。");
              if (recorder.state !== "inactive") recorder.stop();
            }
            if (!failed && e.data.size) chunks.push(e.data);
          };
          recorder.onerror = () => { failed = true; onRecordingError("本场录音失败。"); };
          recorder.onstop = async () => {
            try {
              if (chunks.length && !failed) {
                const response = await fetch(apiBase + "/api/history/" + encodeURIComponent(sid) + "/audio", {
                  method: "POST", headers: {"Content-Type": "audio/webm"}, body: new Blob(chunks, {type: mime}),
                });
                if (!response.ok) throw new Error("HTTP " + response.status);
              }
            } catch (err) { onRecordingError("录音保存失败：" + err.message); }
            finally { resolve(); }
          };
        });
        recorder.start(1000);
        capture = {recorder, finished};
      } catch (_) { onRecordingError("未能启动本地录音，本场语音通话可继续。"); }
    }

    function updateLocalCapture() {
      const recorder = capture?.recorder;
      if (!recorder) return;
      if ((paused || muted) && recorder.state === "recording") recorder.pause();
      if (!paused && !muted && recorder.state === "paused") recorder.resume();
    }

    function appendInputAudio(bytes) {
      if (!bytes || !bytes.length) return;
      frameChunks.push(bytes.slice());
      frameBytes += bytes.length;
    }
    function readInputAudio(target, count) {
      // 一个浏览器音频回调不一定恰好对应 20 ms；跨缓冲块读写以维持固定上游帧大小。
      let filled = 0;
      while (filled < count && frameChunks.length) {
        const chunk = frameChunks[0];
        const take = Math.min(chunk.length, count - filled);
        target.set(chunk.subarray(0, take), filled);
        if (take < chunk.length) frameChunks[0] = chunk.subarray(take);
        else frameChunks.shift();
        filled += take;
      }
      frameBytes -= filled;
    }
    function clearInputAudio() { frameChunks = []; frameBytes = 0; }

    function settleControl(requestId, error, message) {
      const pending = pendingControls.get(requestId);
      if (!pending) return;
      clearTimeout(pending.timer);
      pendingControls.delete(requestId);
      if (error) pending.reject(error);
      else pending.resolve(message);
    }
    function rejectPendingControls(error) {
      for (const requestId of pendingControls.keys()) settleControl(requestId, error);
    }
    function reportUplinkError(socket, error) {
      if (uplinkFailureReported || (socket && socket.failureReported)) return;
      uplinkFailureReported = true;
      if (socket) socket.failureReported = true;
      if (onUplinkError) onUplinkError(error);
    }
    function handleUplinkMessage(socket, event) {
      if (typeof event.data !== "string") return;
      let message;
      try { message = JSON.parse(event.data); } catch (_) { return; }
      const requestId = String(message.request_id || "");
      if (requestId && pendingControls.has(requestId)) {
        if (message.type === "ack") settleControl(requestId, null, message);
        else if (message.type === "error") {
          settleControl(requestId, new Error(message.message || "音频控制失败"));
        }
        return;
      }
      if (message.type === "error") {
        reportUplinkError(socket, new Error(message.message || "音频上行失败"));
      }
    }
    function connectUplink(sessionId, mayRetry = true) {
      if (uplinkSocket && uplinkSessionId === sessionId && uplinkSocket.readyState === WebSocket.OPEN) {
        return Promise.resolve();
      }
      if (uplinkSocket) closeUplink();

      const protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const url = protocol + "//" + location.host + apiBase + "/api/audio/ws?session_id=" + encodeURIComponent(sessionId);
      const socket = new WebSocket(url);
      socket.binaryType = "arraybuffer";
      uplinkSocket = socket;
      uplinkSessionId = sessionId;
      uplinkFailureReported = false;

      return new Promise((resolve, reject) => {
        let opened = false;
        let settled = false;
        const settleConnection = (error) => {
          if (settled) return;
          settled = true;
          clearTimeout(connectTimer);
          if (error) reject(error);
          else resolve();
        };
        const connectTimer = setTimeout(() => {
          socket.intentionalClose = true;
          socket.close();
          settleConnection(new Error("音频 WebSocket 连接超时"));
        }, 10000);

        socket.addEventListener("open", () => {
          opened = true;
          settleConnection();
        }, { once: true });
        socket.addEventListener("message", event => handleUplinkMessage(socket, event));
        socket.addEventListener("error", () => {
          if (!opened) settleConnection(new Error("无法建立音频 WebSocket 连接"));
        });
        socket.addEventListener("close", event => {
          const wasCurrentSocket = uplinkSocket === socket;
          if (wasCurrentSocket) {
            uplinkSocket = null;
            uplinkSessionId = "";
            rejectPendingControls(new Error("音频 WebSocket 已关闭"));
          }
          if (!opened) settleConnection(new Error("音频 WebSocket 连接失败（" + event.code + "）"));
          else if (wasCurrentSocket && mayRetry && !socket.intentionalClose && getSessionId() === sessionId) {
            reconnecting = true;
            stopPump();
            connectUplink(sessionId, false).then(async () => {
              if (sessionId !== getSessionId()) return;
              await sendUplinkControl("mute", {muted});
              await sendUplinkControl("pause", {paused});
              if (!muted && !paused && recording) startPump();
            }).catch(err => {
              if (getSessionId() === sessionId) reportUplinkError(null, err);
            }).finally(() => { reconnecting = false; });
          } else if (wasCurrentSocket && !socket.intentionalClose && getSessionId() === sessionId) {
            reportUplinkError(socket, new Error("音频 WebSocket 已断开（" + event.code + "）"));
          }
        }, { once: true });
      });
    }
    function closeUplink() {
      const socket = uplinkSocket;
      uplinkSocket = null;
      uplinkSessionId = "";
      if (!socket) return;
      socket.intentionalClose = true;
      rejectPendingControls(new Error("音频 WebSocket 已关闭"));
      if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
        socket.close(1000, "client teardown");
      }
    }
    function sendUplinkControl(type, values = {}) {
      const socket = uplinkSocket;
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        return Promise.reject(new Error("音频 WebSocket 尚未连接"));
      }
      const requestId = String(++controlSequence);
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
          settleControl(requestId, new Error("音频控制确认超时"));
        }, 10000);
        pendingControls.set(requestId, { resolve, reject, timer });
        try {
          socket.send(JSON.stringify({ type, request_id: requestId, ...values }));
        } catch (error) {
          settleControl(requestId, error);
        }
      });
    }
    function sendFrame(frame) {
      const sessionId = getSessionId();
      if (!sessionId) return;
      const socket = uplinkSocket;
      if (!socket || socket.readyState !== WebSocket.OPEN || uplinkSessionId !== sessionId) {
        // The socket close handler owns reconnection and terminal error reporting.
        stopPump();
        return;
      }
      try { socket.send(frame); } catch (_) { stopPump(); socket.close(); }
    }
    function nextFrame() {
      const frame = new Uint8Array(inputFrameBytes);
      // 缓冲不足时 Uint8Array 剩余部分保持为 0，以固定 20 ms 节奏发送静音补齐帧。
      if (frameBytes > 0) readInputAudio(frame, Math.min(inputFrameBytes, frameBytes));
      sendFrame(frame);
    }
    function startPump() {
      if (frameTimer || !getSessionId() || paused || muted) return;
      nextFrame();
      frameTimer = setInterval(nextFrame, frameMs);
    }
    function stopPump(clear = true) {
      clearInterval(frameTimer);
      frameTimer = null;
      if (clear) clearInputAudio();
    }
    function sendBufferedFrames() {
      while (getSessionId() && frameBytes > 0) {
        // 结束录音时把尾部不足一帧的字节零填充，保持上游 PCM 帧格式固定。
        const frame = new Uint8Array(inputFrameBytes);
        readInputAudio(frame, Math.min(inputFrameBytes, frameBytes));
        sendFrame(frame);
      }
    }
    async function drainAudio() {
      stopPump(false);
      sendBufferedFrames();
      // 同一 WebSocket 上的 flush ACK 是屏障，确认前面的二进制帧已转发后再关闭会话。
      if (getSessionId()) await sendUplinkControl("flush");
    }
    async function drainAndCommit() {
      stopPump(false);
      sendBufferedFrames();
      if (getSessionId()) await sendUplinkControl("audio_commit");
    }
    async function setUplinkMuted(nextMuted) {
      if (nextMuted) {
        stopPump();
      }
      if (!getSessionId()) return;
      await sendUplinkControl("mute", { muted: nextMuted });
      if (!nextMuted) startPump();
    }
    function updateMicUi() {
      elements.recordBtn.classList.toggle("mic-muted", muted);
      elements.recordBtn.classList.toggle("mic-on", !muted);
      elements.recordBtn.setAttribute("aria-label", muted ? "开启麦克风" : "关闭麦克风");
      elements.recordBtn.title = muted ? "开启麦克风" : "关闭麦克风";
    }
    function setMutedState(nextMuted) {
      muted = !!nextMuted;
      if (muted) stopPump();
      updateLocalCapture();
      clearInputAudio();
      updateMicUi();
      return muted;
    }
    async function startRecording() {
      if (recording || !getSessionId()) return;
      clearInputAudio();
      const generation = ++captureGeneration;
      const sid = getSessionId();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (sid !== getSessionId() || generation !== captureGeneration) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      mediaStream = stream;
      try {
        await configureCapture(stream, sid, generation);
      } catch (error) {
        if (generation === captureGeneration) await stopRecording(false);
        throw error;
      }
    }
    async function configureCapture(stream, sid, generation) {
      recorderContext = new AudioContext();
      recorderSource = recorderContext.createMediaStreamSource(mediaStream);
      const context = recorderContext;
      const accept = (bytes, peak) => {
        if (!recording || muted || paused || reconnecting || generation !== captureGeneration) return;
        elements.meterFill2.style.width = Math.min(100, Math.round(peak * 140)) + "%";
        if (peak > 0.02) onUserVoice();
        appendInputAudio(bytes);
      };
      let worklet = null;
      if (context.audioWorklet) {
        try {
          await context.audioWorklet.addModule(apiBase + "/js/pcm-worklet.js");
          if (generation !== captureGeneration) return;
          worklet = new AudioWorkletNode(context, "interview-pcm");
          worklet.port.onmessage = ({data}) => accept(data.bytes, data.peak);
        } catch (_) { /* Embedded browsers may expose worklets but reject modules. */ }
      }
      if (generation !== captureGeneration) return;
      if (worklet) {
        recorderNode = worklet;
      } else {
        const resampler = new PcmResampler(context.sampleRate);
        recorderNode = context.createScriptProcessor(1024, 1, 1);
        recorderNode.onaudioprocess = event => {
          const input = event.inputBuffer.getChannelData(0);
          let peak = 0;
          for (const sample of input) peak = Math.max(peak, Math.abs(sample));
          accept(resampler.convert(input), peak);
        };
      }
      recorderSource.connect(recorderNode);
      // ScriptProcessor 接到 destination 以持续触发音频回调；麦克风输入本身不被连到扬声器。
      recorderNode.connect(recorderContext.destination);
      recording = true;
      muted = false;
      startLocalCapture(stream, sid);
      startPump();
      updateMicUi();
      elements.recordBtn.disabled = false;
      elements.forceCommitBtn.disabled = false;
      setHeroState("正在听…", "listening");
      setCallBubble("正在听…");
      elements.recordHint.textContent = "全双工通话中，主动回复已开启，面试官将自主引导面试。";
      showCallPage();
    }
    async function stopRecording(commit) {
      captureGeneration++;
      const clip = capture;
      capture = null;
      if (clip && clip.recorder.state !== "inactive") clip.recorder.stop();
      paused = false;
      recording = false;
      elements.meterFill2.style.width = "0%";
      if (recorderNode) recorderNode.disconnect();
      if (recorderSource) recorderSource.disconnect();
      if (mediaStream) mediaStream.getTracks().forEach(track => track.stop());
      if (recorderContext) await recorderContext.close().catch(() => {});
      recorderNode = recorderSource = mediaStream = recorderContext = null;
      try {
        if (commit) await drainAndCommit();
        else stopPump();
      } finally {
        updateMicUi();
        if (clip) await clip.finished;
      }
    }
    async function startPlayback() {
      if (player) player.stop().catch(() => {});
      player = MediaSourcePlayer.supported() ? new MediaSourcePlayer() : new BufferedPlayer();
    }
    async function enqueuePlayback(bytes) {
      if (player) await player.enqueue(bytes);
    }
    async function finishPlayback() {
      if (player && player.finish) await player.finish();
    }
    async function stopPlayback() {
      const previous = player;
      player = null;
      if (previous) await previous.stop();
    }
    function isPlayerBusy() { return !!(player && player.busy()); }
    function isPlayerPlaying() { return !!(player && player.playing()); }

    return {
      startRecording, stopRecording, connectUplink, closeUplink, setUplinkMuted, setMutedState,
      async setPaused(next) {
        await sendUplinkControl("pause", {paused: next});
        paused = next;
        updateLocalCapture();
        if (paused) { stopPump(); await stopPlayback(); }
        else if (recording && !muted) startPump();
      },
      isRecording: () => recording,
      isMuted: () => muted,
      toggleMuted: () => setMutedState(!muted),
      updateMicUi, startPump, drainAudio, drainAndCommit,
      startPlayback, enqueuePlayback, finishPlayback, stopPlayback, isPlayerBusy, isPlayerPlaying,
    };
  }

  window.InterviewAudio = { bytesToBase64, base64ToBytes, create: createAudioController };
})();
