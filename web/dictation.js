(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.TicketDictation = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const MIC_STORAGE_KEY = "ticket_tracker_mic_device_id";

  // 16 kHz Int16 mono PCM capture for Mac Dictation Core
  function downsampleTo16kInt16(chunks, inputRate) {
    const total = chunks.reduce((acc, c) => acc + c.length, 0);
    if (!total) return new Uint8Array(0);
    const merged = new Float32Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }
    const targetRate = 16000;
    const ratio = inputRate / targetRate;
    const outLen = Math.max(1, Math.floor(merged.length / ratio));
    const out = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = merged[idx] || 0;
      const s1 = merged[Math.min(idx + 1, merged.length - 1)] || 0;
      const sample = Math.max(-1, Math.min(1, s0 + (s1 - s0) * frac));
      out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }
    return new Uint8Array(out.buffer);
  }

  function createController({ state, el, escapeHtml, getVoiceProvider, appendFieldText, showToast }) {
    function resetMicButtons() {
      el.titleMicBtn.classList.remove("is-listening");
      el.titleMicBtn.setAttribute("aria-pressed", "false");
      el.titleMicBtn.title = "Click to dictate title";
      el.notesMicBtn.classList.remove("is-listening");
      el.notesMicBtn.setAttribute("aria-pressed", "false");
      el.notesMicBtn.title = "Click to dictate description";
    }

    function cleanupAudioNodes() {
      if (state.speechRecognition) {
        try { state.speechRecognition.stop(); } catch (_) {}
        state.speechRecognition = null;
      }
      if (state.micProcessor) {
        try { state.micProcessor.disconnect(); } catch (_) {}
        state.micProcessor.onaudioprocess = null;
        state.micProcessor = null;
      }
      if (state.micGain) {
        try { state.micGain.disconnect(); } catch (_) {}
        state.micGain = null;
      }
      if (state.micStream) {
        state.micStream.getTracks().forEach(t => t.stop());
        state.micStream = null;
      }
      if (state.micCtx) {
        try { state.micCtx.close(); } catch (_) {}
        state.micCtx = null;
      }
    }

    async function stopAndTranscribe(field) {
      state.activeMicField = null;
      resetMicButtons();
      const chunks = state.micChunks;
      const rate = state.micSampleRate || 16000;
      state.micChunks = [];
      cleanupAudioNodes();

      const pcmBytes = downsampleTo16kInt16(chunks, rate);
      if (pcmBytes.length < 320) {
        el.micStatusBar.classList.remove("is-recording");
        el.micStatusText.textContent = "Recording too short — click mic and speak again.";
        return;
      }

      state.transcribing = true;
      el.titleMicBtn.disabled = true;
      el.notesMicBtn.disabled = true;
      el.micStatusBar.classList.remove("is-recording");
      el.micStatusText.textContent = "Transcribing…";
      el.micStatusBar.hidden = false;

      try {
        const res = await fetch("/api/dictation", {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: pcmBytes
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        if (!data.text) {
          el.micStatusText.textContent = "No speech recognized — try speaking closer to the mic.";
        } else {
          appendFieldText(field, data.text);
          el.micStatusBar.hidden = true;
          showToast(`Dictated into ${field === "title" ? "Title" : "Description"}`);
        }
      } catch (err) {
        el.micStatusText.textContent = `Dictation failed: ${err.message}`;
      } finally {
        state.transcribing = false;
        el.titleMicBtn.disabled = false;
        el.notesMicBtn.disabled = false;
      }
    }

    async function toggleFieldMic(field) {
      if (state.transcribing) return;
      const provider = getVoiceProvider();
      if (provider === "disabled") return;

      if (provider === "web_speech") {
        if (state.activeMicField === field && state.speechRecognition) {
          try { state.speechRecognition.stop(); } catch (_) {}
          return;
        }
        if (state.activeMicField) {
          cleanupAudioNodes();
          state.activeMicField = null;
          resetMicButtons();
        }
        const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRec) {
          el.micStatusBar.classList.remove("is-recording");
          el.micStatusText.textContent = "Browser Web Speech API is not supported in this browser.";
          el.micStatusBar.hidden = false;
          return;
        }
        const rec = new SpeechRec();
        rec.lang = navigator.language || "en-US";
        rec.interimResults = false;
        rec.maxAlternatives = 1;
        state.speechRecognition = rec;
        state.activeMicField = field;

        const btn = field === "title" ? el.titleMicBtn : el.notesMicBtn;
        btn.classList.add("is-listening");
        btn.setAttribute("aria-pressed", "true");
        btn.title = "Click to stop dictation";
        el.micStatusBar.classList.add("is-recording");
        el.micStatusText.textContent = `Listening (${field === "title" ? "Title" : "Description"}) via Web Speech…`;
        el.micStatusBar.hidden = false;

        rec.onresult = ev => {
          const transcript = Array.from(ev.results || [])
            .map(r => r[0]?.transcript || "")
            .join(" ")
            .trim();
          if (transcript) {
            appendFieldText(field, transcript);
            showToast(`Dictated into ${field === "title" ? "Title" : "Description"}`);
          }
        };
        rec.onerror = ev => {
          el.micStatusBar.classList.remove("is-recording");
          el.micStatusText.textContent = `Web Speech error: ${ev.error || "unavailable"}`;
          el.micStatusBar.hidden = false;
        };
        rec.onend = () => {
          state.speechRecognition = null;
          state.activeMicField = null;
          resetMicButtons();
          el.micStatusBar.classList.remove("is-recording");
          if (el.micStatusText.textContent.startsWith("Listening")) {
            el.micStatusBar.hidden = true;
          }
        };
        try {
          rec.start();
        } catch (err) {
          state.speechRecognition = null;
          state.activeMicField = null;
          resetMicButtons();
          el.micStatusBar.classList.remove("is-recording");
          el.micStatusText.textContent = `Web Speech error: ${err.message || "failed to start"}`;
        }
        return;
      }

      if (state.activeMicField === field) {
        await stopAndTranscribe(field);
        return;
      }
      if (state.activeMicField) {
        cleanupAudioNodes();
        state.micChunks = [];
        state.activeMicField = null;
        resetMicButtons();
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        el.micStatusBar.classList.remove("is-recording");
        el.micStatusText.textContent = "Browser microphone API unavailable on this origin.";
        el.micStatusBar.hidden = false;
        return;
      }

      try {
        const savedDeviceId = (() => {
          try { return localStorage.getItem(MIC_STORAGE_KEY) || ""; } catch (_) { return ""; }
        })();
        const audioConstraints = { channelCount: 1, echoCancellation: true, noiseSuppression: true };
        if (savedDeviceId) {
          audioConstraints.deviceId = { ideal: savedDeviceId };
        }
        const stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints });
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        const ctx = new AudioCtx();
        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(4096, 1, 1);
        const gain = ctx.createGain();
        gain.gain.value = 0;

        state.micChunks = [];
        state.micSampleRate = ctx.sampleRate;
        processor.onaudioprocess = ev => {
          const input = ev.inputBuffer.getChannelData(0);
          state.micChunks.push(new Float32Array(input));
        };

        source.connect(processor);
        processor.connect(gain);
        gain.connect(ctx.destination);

        state.micStream = stream;
        state.micCtx = ctx;
        state.micProcessor = processor;
        state.micGain = gain;
        state.activeMicField = field;

        const btn = field === "title" ? el.titleMicBtn : el.notesMicBtn;
        btn.classList.add("is-listening");
        btn.setAttribute("aria-pressed", "true");
        btn.title = "Click to stop dictation";
        el.micStatusBar.classList.add("is-recording");
        el.micStatusText.textContent = `Recording ${field === "title" ? "Title" : "Description"}… click mic again to stop`;
        el.micStatusBar.hidden = false;
      } catch (err) {
        cleanupAudioNodes();
        el.micStatusBar.classList.remove("is-recording");
        el.micStatusText.textContent = `Mic error: ${err.message || "permission denied"}`;
        el.micStatusBar.hidden = false;
      }
    }

    async function loadMicDevices() {
      const savedId = (() => {
        try { return localStorage.getItem(MIC_STORAGE_KEY) || ""; } catch (_) { return ""; }
      })();
      let optionsHtml = `<option value="">System default microphone</option>`;
      try {
        if (navigator.mediaDevices && typeof navigator.mediaDevices.enumerateDevices === "function") {
          const devices = await navigator.mediaDevices.enumerateDevices();
          const mics = devices.filter(dev => dev.kind === "audioinput");
          mics.forEach((dev, idx) => {
            const id = dev.deviceId || "";
            if (!id) return;
            const label = dev.label || `Microphone ${idx + 1}`;
            optionsHtml += `<option value="${escapeHtml(id)}">${escapeHtml(label)}</option>`;
          });
        }
      } catch (_) {}
      el.settingsMicDevice.innerHTML = optionsHtml;
      if ([...el.settingsMicDevice.options].some(o => o.value === savedId)) {
        el.settingsMicDevice.value = savedId;
      }
    }

    function bindEvents() {
      el.titleMicBtn.addEventListener("click", () => toggleFieldMic("title"));
      el.notesMicBtn.addEventListener("click", () => toggleFieldMic("notes"));
      el.settingsMicDevice.addEventListener("change", () => {
        try {
          if (el.settingsMicDevice.value) {
            localStorage.setItem(MIC_STORAGE_KEY, el.settingsMicDevice.value);
          } else {
            localStorage.removeItem(MIC_STORAGE_KEY);
          }
        } catch (_) {}
        showToast("Saved browser microphone preference");
      });
      el.settingsRefreshMicsBtn.addEventListener("click", loadMicDevices);
    }

    return {
      resetMicButtons,
      cleanupAudioNodes,
      stopAndTranscribe,
      toggleFieldMic,
      loadMicDevices,
      bindEvents
    };
  }

  return {
    MIC_STORAGE_KEY,
    downsampleTo16kInt16,
    createController
  };
});
