"use strict";

// Advance in integer units of 1/16000 of an input sample, including across callbacks.
class PcmResampler {
  constructor(inputRate, targetRate = 16000) {
    this.inputRate = inputRate;
    this.targetRate = targetRate;
    this.seen = 0;
    this.next = 0;
    this.previous = 0;
  }

  convert(samples) {
    if (!samples.length) return new Uint8Array();
    const end = this.seen + samples.length - 1;
    const count = Math.max(0, Math.floor((end * this.targetRate - this.next) / this.inputRate) + 1);
    const output = new Int16Array(count);
    for (let i = 0; i < count; i++, this.next += this.inputRate) {
      const index = Math.floor(this.next / this.targetRate) - this.seen;
      const fraction = (this.next % this.targetRate) / this.targetRate;
      const a = index < 0 ? this.previous : samples[index];
      const b = samples[index + 1] ?? a;
      const value = Math.max(-1, Math.min(1, a + (b - a) * fraction));
      output[i] = value * (value < 0 ? 32768 : 32767);
    }
    this.previous = samples[samples.length - 1];
    this.seen += samples.length;
    return new Uint8Array(output.buffer);
  }
}

if (typeof AudioWorkletProcessor !== "undefined") {
  registerProcessor("interview-pcm", class extends AudioWorkletProcessor {
    constructor() {
      super();
      this.resampler = new PcmResampler(sampleRate);
    }
    process(inputs) {
      const channel = inputs[0]?.[0];
      if (channel?.length) {
        const bytes = this.resampler.convert(channel);
        let peak = 0;
        for (const sample of channel) peak = Math.max(peak, Math.abs(sample));
        this.port.postMessage({bytes, peak}, [bytes.buffer]);
      }
      return true;
    }
  });
} else {
  globalThis.PcmResampler = PcmResampler;
}
