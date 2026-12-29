// Runs inside the meeting page before Teams does: the agent's "microphone" is our own audio stream,
// and whatever the other people say is cut into utterances and handed to Python.
(() => {
  let ctx, mouth, ears, listenAgain, speaking = false, streams = 0, peak = 0, playing = null, talkedOver = 0;
  const own = new WeakSet(), seen = new WeakSet();
  // A copy of our own voice is still our own voice, so copies are remembered too.
  const cloneTrack = MediaStreamTrack.prototype.clone;
  MediaStreamTrack.prototype.clone = function () {
    const copy = cloneTrack.call(this);
    if (own.has(this)) own.add(copy);
    return copy;
  };
  // Listen to every audio track that is not our own voice, however the page receives it.
  function listen(track) {
    if (track.kind !== 'audio' || own.has(track) || seen.has(track)) return;
    seen.add(track); streams++;
    setup(); ctx.resume();
    const stream = new MediaStream([track]);
    // Chrome only feeds remote audio into Web Audio once a media element is playing it.
    const sink = new Audio(); sink.muted = true; sink.srcObject = stream; sink.play().catch(() => {});
    ctx.createMediaStreamSource(stream).connect(ears);
  }
  // Tells the app whether any meeting sound is arriving.
  setInterval(() => { if (streams) window.agentStats?.(streams, peak); peak = 0; }, 5000);
  function setup() {
    if (ctx) return;
    ctx = new AudioContext({ sampleRate: 48000 });
    mouth = ctx.createMediaStreamDestination();
    mouth.stream.getTracks().forEach(track => own.add(track));
    ears = ctx.createScriptProcessor(4096, 1, 1);
    const silent = ctx.createGain(); silent.gain.value = 0;
    ears.connect(silent).connect(ctx.destination);
    let chunks = [], quiet = 0, voiced = 0, before = [];  // sound collected for the current utterance
    ears.onaudioprocess = e => {
      const data = new Float32Array(e.inputBuffer.getChannelData(0));
      const level = Math.sqrt(data.reduce((s, x) => s + x * x, 0) / data.length);
      peak = Math.max(peak, level);
      const loud = level > 0.012;
      const seconds = data.length / ctx.sampleRate;
      if (speaking) {
        // Someone talking over the agent for half a second makes it stop and listen.
        if (level > 0.03) { talkedOver += seconds; chunks.push(data); } else { talkedOver = 0; chunks = []; }
        if (talkedOver < 0.45) return;
        speaking = false; clearTimeout(listenAgain); playing?.stop(); window.agentInterrupted?.();
        voiced = talkedOver; quiet = 0; talkedOver = 0;
        return;
      }
      if (!chunks.length && !loud) { before = [...before, data].slice(-4); return; }
      if (!chunks.length) chunks = [...before];
      chunks.push(data);
      if (loud) { voiced += seconds; quiet = 0; } else quiet += seconds;
      if (quiet > 1.5 || chunks.length * seconds > 40) {
        if (voiced > 0.5) window.agentHeard?.(wav(chunks));
        chunks = []; voiced = quiet = 0;
      }
    };
  }
  // 16 kHz mono WAV, base64.
  function wav(chunks) {
    const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
    chunks.reduce((at, c) => { all.set(c, at); return at + c.length; }, 0);
    const step = ctx.sampleRate / 16000, n = Math.floor(all.length / step);
    const view = new DataView(new ArrayBuffer(44 + n * 2));
    const tag = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    tag(0, 'RIFF'); view.setUint32(4, 36 + n * 2, true); tag(8, 'WAVE'); tag(12, 'fmt ');
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, 16000, true); view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    tag(36, 'data'); view.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) {
      const from = Math.floor(i * step), to = Math.max(from + 1, Math.floor((i + 1) * step));
      let sum = 0;
      for (let k = from; k < to; k++) sum += all[k];
      view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, sum / (to - from))) * 32767, true);
    }
    let text = ''; const bytes = new Uint8Array(view.buffer);
    for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return btoa(text);
  }

  // The agent's "camera": a slowly breathing orb instead of the browser's green test pattern.
  let camera;
  function picture() {
    if (camera) return camera;
    const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 360 });
    const g = canvas.getContext('2d');
    const draw = () => {
      const r = 84 + 5 * Math.sin(Date.now() / 700);
      g.fillStyle = '#fff'; g.fillRect(0, 0, 640, 360);
      const fill = g.createRadialGradient(290, 120, 10, 320, 160, r);
      fill.addColorStop(0, '#c9a46a'); fill.addColorStop(0.55, '#9e1b32'); fill.addColorStop(1, '#121110');
      g.fillStyle = fill; g.beginPath(); g.arc(320, 160, r, 0, 7); g.fill();
      g.fillStyle = '#fff'; g.font = '700 46px Segoe UI, sans-serif'; g.textAlign = 'center'; g.fillText('AI', 320, 177);
      g.fillStyle = '#121110'; g.font = '600 24px Segoe UI, sans-serif'; g.fillText('AI research agent', 320, 312);
    };
    draw(); setInterval(draw, 100);
    return (camera = canvas.captureStream(10));
  }

  const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async constraints => {
    const tracks = [];
    if (constraints?.video) tracks.push(...picture().getVideoTracks().map(t => t.clone()));
    if (constraints?.audio) {
      setup(); await ctx.resume();
      tracks.push(...mouth.stream.getAudioTracks().map(t => { const copy = t.clone(); own.add(copy); return copy; }));
    }
    return tracks.length ? new MediaStream(tracks) : original(constraints);
  };

  const Peer = window.RTCPeerConnection;
  window.RTCPeerConnection = window.webkitRTCPeerConnection = class extends Peer {
    constructor(...args) {
      super(...args);
      this.addEventListener('track', event => listen(event.track));
    }
  };
  const source = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'srcObject');
  Object.defineProperty(HTMLMediaElement.prototype, 'srcObject', {
    ...source,
    set(value) {
      source.set.call(this, value);
      if (value instanceof MediaStream) value.getAudioTracks().forEach(listen);
    },
  });

  window.agentSpeak = async (base64, aside) => {
    setup(); await ctx.resume();
    const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
    const source = ctx.createBufferSource();
    source.buffer = await ctx.decodeAudioData(bytes.buffer);
    source.connect(mouth);
    if (aside) return new Promise(done => { source.onended = done; source.start(); });
    clearTimeout(listenAgain);
    talkedOver = 0;
    playing = source;
    speaking = true;
    await new Promise(done => { source.onended = done; source.start(); });
    if (speaking) listenAgain = setTimeout(() => { speaking = false; }, 400);
  };
})();
