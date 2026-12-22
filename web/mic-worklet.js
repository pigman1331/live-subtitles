registerProcessor('tap', class extends AudioWorkletProcessor {
  constructor() { super(); this.b = new Float32Array(4096); this.n = 0; }
  process([input]) {
    if (input.length) {
      for (let i = 0; i < input[0].length; i++) {
        let s = 0;
        for (const c of input) s += c[i];
        this.b[this.n++] = s / input.length;
        if (this.n === 4096) { this.port.postMessage(this.b); this.b = new Float32Array(4096); this.n = 0; }
      }
    }
    return true;
  }
});
