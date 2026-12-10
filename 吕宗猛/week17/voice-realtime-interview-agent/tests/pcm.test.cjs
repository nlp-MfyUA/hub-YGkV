const test = require("node:test");
const assert = require("node:assert/strict");
require("../static/js/pcm-worklet.js");

for (const rate of [44100, 48000]) {
  test(rate + " Hz callbacks match continuous 16 kHz conversion", () => {
    const samples = Float32Array.from({length: rate}, (_, i) => Math.sin(i * 0.012));
    const expected = new PcmResampler(rate).convert(samples);
    const stream = new PcmResampler(rate);
    const chunks = [];
    for (let i = 0; i < samples.length; i += 128) chunks.push(Buffer.from(stream.convert(samples.subarray(i, i + 128))));
    assert.equal(expected.byteLength, 32000);
    assert.deepEqual(Buffer.concat(chunks), Buffer.from(expected));
  });
}
