/* Minimal GIF89a encoder — animated, transparency, no dependencies.

   Written for the OUTLIERS sprite studio so the page can build a GIF from a
   canvas offline, with no CDN and no build step. Pixel art usually lands under
   256 unique colours, in which case the palette is exact; anything richer falls
   back to median cut.

   encodeGIF([{data:Uint8ClampedArray RGBA, width, height}, ...],
             {delay, loop, scale}) -> Uint8Array          delay is milliseconds.

   `scale` blows the image up by an integer factor with nearest-neighbour
   sampling, after quantisation. Upscaling pixel art adds no new colours, so
   doing it on the index array instead of the pixels keeps encode time tied to
   the sprite's real size rather than to the size of the file you asked for. */
(function (root) {
  "use strict";

  /* A growable byte buffer. A plain array would cost a push per byte, and a
     full-size GIF here runs to megabytes. */
  function ByteStream() { this.buf = new Uint8Array(1 << 16); this.len = 0; }
  ByteStream.prototype.room = function (n) {
    if (this.len + n <= this.buf.length) return;
    var cap = this.buf.length;
    while (cap < this.len + n) cap *= 2;
    var next = new Uint8Array(cap);
    next.set(this.buf.subarray(0, this.len));
    this.buf = next;
  };
  ByteStream.prototype.byte = function (v) {
    this.room(1);
    this.buf[this.len++] = v;
  };
  ByteStream.prototype.short = function (v) { this.byte(v); this.byte(v >> 8); };
  ByteStream.prototype.str = function (s) {
    this.room(s.length);
    for (var i = 0; i < s.length; i++) this.buf[this.len++] = s.charCodeAt(i);
  };
  ByteStream.prototype.chunk = function (src, n) {   // one GIF sub-block
    this.room(n + 1);
    this.buf[this.len++] = n;
    this.buf.set(src.subarray(0, n), this.len);
    this.len += n;
  };
  ByteStream.prototype.done = function () { return this.buf.slice(0, this.len); };

  /* ---- palette ---------------------------------------------------------- */

  /* Returns {palette:[[r,g,b],...], indices:[Uint8Array per frame], transparent}
     Fully transparent pixels (alpha < 128) all collapse onto one reserved slot. */
  function buildPalette(frames) {
    var counts = new Map(), i, j, d, key;
    for (i = 0; i < frames.length; i++) {
      d = frames[i].data;
      for (j = 0; j < d.length; j += 4) {
        if (d[j + 3] < 128) continue;
        key = (d[j] << 16) | (d[j + 1] << 8) | d[j + 2];
        counts.set(key, (counts.get(key) || 0) + 1);
      }
    }

    var colors;
    if (counts.size <= 255) {
      colors = Array.from(counts.keys()).map(unpack);
    } else {
      colors = medianCut(counts, 255);
    }
    if (!colors.length) colors = [[0, 0, 0]];

    // Exact lookup first, nearest-colour search only for the median-cut case.
    var exact = new Map();
    for (i = 0; i < colors.length; i++) exact.set(pack(colors[i]), i);

    var cache = new Map();
    function indexOf(r, g, b) {
      var k = (r << 16) | (g << 8) | b;
      var hit = exact.get(k);
      if (hit !== undefined) return hit;
      hit = cache.get(k);
      if (hit !== undefined) return hit;
      var best = 0, bestD = Infinity, c, dr, dg, db, dist;
      for (var n = 0; n < colors.length; n++) {
        c = colors[n];
        dr = r - c[0]; dg = g - c[1]; db = b - c[2];
        dist = dr * dr * CHANNEL_WEIGHT[0] + dg * dg * CHANNEL_WEIGHT[1]
              + db * db * CHANNEL_WEIGHT[2];
        if (dist < bestD) { bestD = dist; best = n; }
      }
      cache.set(k, best);
      return best;
    }

    var transparent = colors.length;                  // one slot past the colours
    var indices = frames.map(function (f) {
      var out = new Uint8Array(f.width * f.height), p = 0, dd = f.data;
      for (var k = 0; k < dd.length; k += 4, p++) {
        out[p] = dd[k + 3] < 128 ? transparent : indexOf(dd[k], dd[k + 1], dd[k + 2]);
      }
      return out;
    });

    var table = colors.slice();
    table.push([0, 0, 0]);                            // the transparent entry
    return { palette: table, indices: indices, transparent: transparent };
  }

  function pack(c) { return (c[0] << 16) | (c[1] << 8) | c[2]; }
  function unpack(k) { return [(k >> 16) & 0xff, (k >> 8) & 0xff, k & 0xff]; }

  /* Population-weighted median cut. Entries are [r,g,b,pixelCount]: weighting by
     count keeps the palette on the colours that actually cover area, which for a
     sprite means skin and cloth rather than one-off anti-aliasing pixels. */
  function medianCut(counts, max) {
    var entries = [];
    counts.forEach(function (n, k) {
      var c = unpack(k);
      entries.push([c[0], c[1], c[2], n]);
    });

    var boxes = [makeBox(entries)];
    while (boxes.length < max) {
      // split whichever box carries the most weighted squared error
      var target = -1, score = 0;
      for (var i = 0; i < boxes.length; i++) {
        if (boxes[i].items.length > 1 && boxes[i].error > score) {
          score = boxes[i].error; target = i;
        }
      }
      if (target < 0) break;

      var box = boxes[target], axis = box.axis;
      box.items.sort(function (p, q) { return p[axis] - q[axis]; });
      var half = box.weight / 2, acc = 0, cut = 0;
      for (var j = 0; j < box.items.length - 1; j++) {
        acc += box.items[j][3];
        if (acc >= half) { cut = j + 1; break; }
      }
      if (cut === 0) cut = box.items.length >> 1;
      boxes.splice(target, 1, makeBox(box.items.slice(0, cut)),
                              makeBox(box.items.slice(cut)));
    }
    return refine(entries, boxes.map(function (b) { return b.color; }));
  }

  /* A few Lloyd iterations over the unique colours. Median cut alone leaves
     palette entries sitting off-centre in their cluster; this pulls each one to
     the weighted mean of the colours that actually map to it. */
  function refine(entries, palette, rounds) {
    var k = palette.length;
    if (k < 2) return palette;
    rounds = rounds || 4;
    var sums = new Float64Array(k * 4);

    for (var it = 0; it < rounds; it++) {
      sums.fill(0);
      for (var e = 0; e < entries.length; e++) {
        var r = entries[e][0], g = entries[e][1], b = entries[e][2], n = entries[e][3];
        var best = 0, bestD = Infinity;
        for (var p = 0; p < k; p++) {
          var c = palette[p];
          var dr = r - c[0], dg = g - c[1], db = b - c[2];
          var d = dr * dr * CHANNEL_WEIGHT[0] + dg * dg * CHANNEL_WEIGHT[1]
                + db * db * CHANNEL_WEIGHT[2];
          if (d < bestD) { bestD = d; best = p; }
        }
        var o = best * 4;
        sums[o] += r * n; sums[o + 1] += g * n; sums[o + 2] += b * n; sums[o + 3] += n;
      }
      for (var q = 0; q < k; q++) {
        var w = sums[q * 4 + 3];
        if (!w) continue;                              // empty cluster keeps its colour
        palette[q] = [Math.round(sums[q * 4] / w),
                      Math.round(sums[q * 4 + 1] / w),
                      Math.round(sums[q * 4 + 2] / w)];
      }
    }
    return palette;
  }

  var CHANNEL_WEIGHT = [3, 6, 1];                      // the eye weighs green most

  function makeBox(items) {
    var sum = [0, 0, 0], sq = [0, 0, 0], weight = 0, i, a, v, n;
    for (i = 0; i < items.length; i++) {
      n = items[i][3];
      weight += n;
      for (a = 0; a < 3; a++) {
        v = items[i][a];
        sum[a] += v * n;
        sq[a] += v * v * n;
      }
    }
    var mean = [sum[0] / weight, sum[1] / weight, sum[2] / weight];
    var axis = 0, axisVar = -1, error = 0;
    for (a = 0; a < 3; a++) {
      var variance = Math.max(0, sq[a] - sum[a] * mean[a]) * CHANNEL_WEIGHT[a];
      error += variance;
      if (variance > axisVar) { axisVar = variance; axis = a; }
    }
    return {
      items: items, weight: weight, axis: axis, error: error,
      color: [Math.round(mean[0]), Math.round(mean[1]), Math.round(mean[2])]
    };
  }

  /* ---- LZW -------------------------------------------------------------- */

  /* The dictionary is a flat table indexed by prefix*256 + pixel rather than a
     Map — one array read per pixel, and a GIF at 8x can run to tens of millions
     of pixels. Entries carry a generation stamp so a dictionary reset is a
     counter bump instead of clearing a million slots. */
  var DICT = new Int32Array(4096 * 256);
  var DICT_GEN = 0;
  var GEN_MAX = 0x7ffff;                               // gen << 12 must stay positive

  function nextGen() {
    if (++DICT_GEN > GEN_MAX) { DICT.fill(0); DICT_GEN = 1; }
    return DICT_GEN;
  }

  function lzw(indices, minCodeSize, out) {
    var clear = 1 << minCodeSize, eoi = clear + 1;
    var next = eoi + 1, codeSize = minCodeSize + 1;
    var bits = 0, bitCount = 0;
    var chunk = new Uint8Array(255), chunkLen = 0;
    var gen = nextGen();

    function emit(code) {
      bits |= code << bitCount;
      bitCount += codeSize;
      while (bitCount >= 8) {
        chunk[chunkLen++] = bits & 0xff;
        bits >>>= 8;
        bitCount -= 8;
        if (chunkLen === 255) { out.chunk(chunk, 255); chunkLen = 0; }
      }
    }

    emit(clear);
    var prefix = indices.length ? indices[0] : eoi;
    for (var i = 1; i < indices.length; i++) {
      var k = indices[i], key = (prefix << 8) | k, v = DICT[key];
      if ((v >>> 12) === gen) { prefix = v & 0xfff; continue; }
      emit(prefix);
      if (next < 4096) {
        DICT[key] = (gen << 12) | next++;
        if (next > (1 << codeSize) && codeSize < 12) codeSize++;
      } else {
        emit(clear);
        gen = nextGen();                               // wipes the table logically
        next = eoi + 1;
        codeSize = minCodeSize + 1;
      }
      prefix = k;
    }
    if (indices.length) emit(prefix);
    emit(eoi);
    if (bitCount > 0) chunk[chunkLen++] = bits & 0xff;
    if (chunkLen) out.chunk(chunk, chunkLen);
    out.byte(0);                                       // block terminator
  }

  function magnify(src, w, h, scale) {
    var out = new Uint8Array(w * scale * h * scale), row = w * scale;
    for (var y = 0; y < h; y++) {
      var base = y * scale * row;
      for (var x = 0; x < w; x++) {
        var v = src[y * w + x], sx = x * scale;
        for (var i = 0; i < scale; i++) out[base + sx + i] = v;
      }
      for (var r = 1; r < scale; r++) {                 // copy the finished row down
        out.copyWithin(base + r * row, base, base + row);
      }
    }
    return out;
  }

  /* ---- container -------------------------------------------------------- */

  /* One frame at a time, so a caller that cares about a responsive UI can drive
     it across several turns of the event loop. Phase 0 is the palette pass —
     it is the one unavoidably chunky step, and it runs before any frame does. */
  function createEncoder(frames, opts) {
    opts = opts || {};
    if (!frames.length) throw new Error("encodeGIF: no frames");

    var scale = Math.max(1, Math.round(opts.scale || 1));
    var sw = frames[0].width, sh = frames[0].height;
    var st = {
      total: frames.length + 1,                        // +1 for the palette pass
      done: 0,
      frame: 0,
      scale: scale, sw: sw, sh: sh,
      w: sw * scale, h: sh * scale,
      delay: Math.max(2, Math.round((opts.delay == null ? 100 : opts.delay) / 10)),
      loop: opts.loop == null ? 0 : opts.loop,
      frames: frames, s: null, q: null, minCodeSize: 0
    };

    function header() {
      var q = st.q = buildPalette(st.frames);
      var bits = 1;
      while ((1 << bits) < q.palette.length) bits++;   // table size is a power of two
      if (bits > 8) bits = 8;
      st.minCodeSize = Math.max(2, bits);

      var s = st.s = new ByteStream();
      s.str("GIF89a");
      s.short(st.w); s.short(st.h);
      s.byte(0x80 | ((bits - 1) << 4) | (bits - 1));   // global table, 8-bit colour
      s.byte(q.transparent); s.byte(0);
      for (var i = 0, n = 1 << bits; i < n; i++) {
        var c = q.palette[i] || [0, 0, 0];
        s.byte(c[0]); s.byte(c[1]); s.byte(c[2]);
      }
      s.byte(0x21); s.byte(0xff); s.byte(11);
      s.str("NETSCAPE2.0");
      s.byte(3); s.byte(1); s.short(st.loop); s.byte(0);
    }

    function frame(i) {
      var s = st.s, q = st.q;
      s.byte(0x21); s.byte(0xf9); s.byte(4);
      s.byte((2 << 2) | 1);                            // restore to background + transparency
      s.short(st.delay);
      s.byte(q.transparent);
      s.byte(0);

      s.byte(0x2c);
      s.short(0); s.short(0); s.short(st.w); s.short(st.h);
      s.byte(0);                                       // no local table, not interlaced
      s.byte(st.minCodeSize);

      var idx = q.indices[i];
      if (st.scale > 1) idx = magnify(idx, st.sw, st.sh, st.scale);
      lzw(idx, st.minCodeSize, s);
      q.indices[i] = null;                             // let the big arrays go
    }

    st.next = function () {
      if (!st.s) { header(); st.done = 1; return true; }
      if (st.frame < st.frames.length) {
        frame(st.frame++);
        st.done = st.frame + 1;
        return st.frame < st.frames.length;
      }
      return false;
    };
    st.result = function () {
      st.s.byte(0x3b);
      return st.s.done();
    };
    return st;
  }

  function encodeGIF(frames, opts) {
    var e = createEncoder(frames, opts);
    while (e.next()) { /* keep going */ }
    return e.result();
  }

  /* Same output, spread over the event loop. onProgress(done, total) fires
     between slices so a progress bar can actually paint. */
  function encodeGIFAsync(frames, opts, onProgress) {
    return new Promise(function (resolve, reject) {
      var e;
      try { e = createEncoder(frames, opts); } catch (err) { return reject(err); }
      if (onProgress) onProgress(0, e.total);

      function pump() {
        try {
          var t0 = now(), more;
          do { more = e.next(); } while (more && now() - t0 < 50);
          if (onProgress) onProgress(e.done, e.total);
          if (more) setTimeout(pump, 0);
          else resolve(e.result());
        } catch (err) { reject(err); }
      }
      setTimeout(pump, 0);                             // let the first paint land
    });
  }

  function now() {
    return typeof performance !== "undefined" ? performance.now() : Date.now();
  }

  root.encodeGIF = encodeGIF;
  root.encodeGIFAsync = encodeGIFAsync;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { encodeGIF: encodeGIF, encodeGIFAsync: encodeGIFAsync };
  }
})(typeof window !== "undefined" ? window : globalThis);
