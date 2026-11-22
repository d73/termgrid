// Bounded output held while a tile is being moved or resized.
export class DragBuffer {
  constructor(limit = 2 * 1024 * 1024, frameLimit = 4096) {
    this.limit = limit;
    this.frameLimit = frameLimit;
    this.frames = [];
    this.bytes = 0;
    this.overflow = false;
  }

  push(frame) {
    if (this.overflow) return false;
    if (this.bytes + frame.byteLength > this.limit || this.frames.length >= this.frameLimit) {
      this.frames = [];
      this.bytes = 0;
      this.overflow = true;
      return false;
    }
    this.frames.push(frame);
    this.bytes += frame.byteLength;
    return true;
  }

  markReplayEnd(epoch) {
    if (this.overflow) return false;
    if (this.frames.length >= this.frameLimit) {
      this.frames = []; this.bytes = 0; this.overflow = true;
      return false;
    }
    this.frames.push({ replayEnd: epoch });
    return true;
  }

  take() {
    const result = { frames: this.frames, overflow: this.overflow };
    this.frames = [];
    this.bytes = 0;
    this.overflow = false;
    return result;
  }
}
