'use strict';
let decoderLoad = null;
function ensureKidswayDecoder() {
  if (globalThis.ZXingBrowser?.BrowserMultiFormatOneDReader) return Promise.resolve();
  if (decoderLoad) return decoderLoad;
  decoderLoad = new Promise((resolve,reject)=>{
    const script=document.createElement('script');
    script.setAttribute('data-cfasync','false');
    script.src='/scanner-decoder.js?v=1.3.0&retry='+Date.now();
    const timeout=setTimeout(()=>finish(new Error('Scanner load timed out.')),8000);
    function finish(error) {
      clearTimeout(timeout);script.onload=null;script.onerror=null;script.remove();
      if(error)reject(error);else resolve();
    }
    script.onload=()=>finish(globalThis.ZXingBrowser?.BrowserMultiFormatOneDReader ? null : new Error('Scanner library unavailable.'));
    script.onerror=()=>finish(new Error('Scanner download failed.'));
    document.head.appendChild(script);
  }).finally(()=>{decoderLoad=null;});
  return decoderLoad;
}
// Local-only decoding. Camera frames never leave the device.
class KidswayCamera {
  constructor(view) {
    this.view = view;
    this.generation = 0;
    this.controls = null;
    this.stream = null;
    this.video = null;
  }

  release() {
    const controls = this.controls;
    this.controls = null;
    try { Promise.resolve(controls?.stop()).catch(()=>{}); } catch { /* Tracks are stopped below too. */ }
    this.stream?.getTracks().forEach(track=>track.stop());
    this.stream = null;
    if (this.video) { this.video.srcObject = null; this.video = null; }
  }

  stop() {
    this.generation++;
    this.release();
  }

  async start(deviceId) {
    const generation = ++this.generation;
    this.release();
    this.view.onStatus('Opening the camera…');
    if (!globalThis.isSecureContext) {
      this.view.onError('Camera scanning needs a secure HTTPS address. Open the bank using its HTTPS address, or enter the card number instead.');
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      this.view.onError('This browser cannot open a camera. Try Safari or Chrome, or enter the card number instead.');
      return;
    }
    try {
      await ensureKidswayDecoder();
    } catch {
      if (generation !== this.generation) return;
      this.view.onError('The barcode scanner could not load. Reload the page or enter the card number instead.');
      return;
    }
    if (generation !== this.generation) return;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { ...(deviceId ? {deviceId:{exact:deviceId}} : {facingMode:{ideal:'environment'}}), width:{ideal:1920}, height:{ideal:1080} }
      });
      if (generation !== this.generation) { stream.getTracks().forEach(track=>track.stop()); return; }
      this.stream = stream;
      // Use a new video for every session so late cleanup cannot affect a switched camera.
      const video = this.view.createVideo();
      this.video = video;
      const reader = new ZXingBrowser.BrowserMultiFormatOneDReader(new Map(), {delayBetweenScanAttempts:120, delayBetweenScanSuccess:120, tryPlayVideoTimeout:8000});
      reader.possibleFormats = [ZXingBrowser.BarcodeFormat.CODE_39];
      let previous = '', previousTime = 0;
      const controls = await reader.decodeFromStream(stream, video, (result, error, callbackControls)=>{
        if (generation !== this.generation) return;
        if (!result) return; // No barcode in this frame is normal while aiming.
        const code = String(result.getText()).trim();
        if (!/^\d{10}$/.test(code)) {
          previous = '';
          this.view.onStatus('That is not a KidsWay Card number. Aim at the barcode on a KidsWay Card.');
          return;
        }
        const time = Date.now();
        if (previous !== code || time - previousTime > 1500) {
          previous = code; previousTime = time;
          this.view.onStatus('Card spotted. Hold it steady…');
          return;
        }
        this.controls = callbackControls;
        this.stop(); // Stop video before opening an account or returning to a replacement form.
        this.view.onScan(code);
      });
      if (generation !== this.generation) {
        try { await controls.stop(); } catch { /* The stream is already stopped. */ }
        stream.getTracks().forEach(track=>track.stop());
        return;
      }
      this.controls = controls;
      this.view.onStatus('Hold the card steady with the whole barcode in view.');
      if (navigator.mediaDevices.enumerateDevices) {
        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          if (generation === this.generation) this.view.onDevices(devices.filter(d=>d.kind==='videoinput'), stream.getVideoTracks()[0]?.getSettings?.().deviceId);
        } catch { /* The rear camera remains usable if device listing is unavailable. */ }
      }
    } catch (error) {
      stream?.getTracks().forEach(track=>track.stop());
      if (generation !== this.generation) return;
      this.release();
      const messages = {
        NotAllowedError:'Camera permission was not granted. Allow camera access for this bank in your browser settings, then try again. You can also enter the card number.',
        SecurityError:'Camera access is blocked by this browser. Check the site camera permissions or enter the card number.',
        NotFoundError:'No camera was found. Connect a camera or enter the card number.',
        NotReadableError:'The camera is busy or unavailable. Close other camera apps, then try again.',
        OverconstrainedError:'That camera is unavailable. Try another camera or enter the card number.'
      };
      this.view.onError(messages[error.name] || 'The camera could not start. Try again, or enter the card number instead.');
    }
  }
}
globalThis.KidswayCamera = KidswayCamera;
