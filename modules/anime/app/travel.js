'use strict';

// A local copy for a device with no connection to the Pi. Only freshly
// rasterized pixels and generated PDF instructions enter the file.
const travelPDF = async (book, signal, progress) => {
  const {id, pages, page, mode, offset = 0} = book;
  const tooLarge = new Error('This book is too large for a phone PDF. Download the original archive instead.');
  const mib = 1024 * 1024;
  const canvas = document.createElement('canvas');
  const parts = [], kids = [], offsets = [0, 0]; // Reserve object 1 for the page tree.
  let bytes = 0, pixels = 0, input = 0, destination;

  // Strings below are generated ASCII. Keep JPEG blobs intact rather than
  // copying the whole book into a second buffer to calculate xref offsets.
  function write(...chunks) {
    for (const chunk of chunks) {
      bytes += typeof chunk === 'string' ? chunk.length : chunk.size;
      if (bytes > 64 * mib) throw tooLarge;
      parts.push(chunk);
    }
  }

  function object(...chunks) {
    const number = offsets.length;
    offsets.push(bytes);
    write(number + ' 0 obj\n', ...chunks, '\nendobj\n');
    return number + ' 0 R';
  }

  async function image(number) {
    const request = new AbortController();
    const stop = () => request.abort();
    signal.addEventListener('abort', stop, {once: true});
    const timer = setTimeout(stop, 30000);
    try {
      const response = await fetch('./books/' + id + '/' + number, {
        cache: 'no-store', mode: 'same-origin', credentials: 'same-origin', redirect: 'error',
        referrerPolicy: 'no-referrer', signal: request.signal
      });
      const type = response.headers.get('Content-Type');
      if (response.status !== 200 || !['image/png', 'image/jpeg', 'image/webp'].includes(type)) throw new Error();
      const reader = response.body.getReader();
      const chunks = [];
      let size = 0;
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        size += value.byteLength;
        input += value.byteLength;
        if (size > 8 * mib || input > 256 * mib) throw tooLarge;
        chunks.push(value);
      }
      signal.throwIfAborted();
      return createImageBitmap(new Blob(chunks, {type}), {imageOrientation: 'from-image'});
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', stop);
      stop();
    }
  }

  async function addPage(bitmap, number) {
    pixels += bitmap.width * bitmap.height;
    if (!bitmap.width || !bitmap.height || bitmap.width > 16384 || bitmap.height > 16384 ||
        bitmap.width * bitmap.height > 30000000 || pixels > 512000000) throw tooLarge;
    const w = Math.min(bitmap.width, 1600);
    const h = Math.max(1, Math.round(bitmap.height * w / bitmap.width));
    const images = [];
    let commands = '';
    // A tall strip stays one PDF page. Draw top to bottom in small canvases
    // and place each slice from the bottom-left origin of the PDF page.
    canvas.width = w;
    for (let top = 0; top < h; top += 3072) {
      signal.throwIfAborted();
      const rows = Math.min(h - top, 3072);
      canvas.height = rows;
      const ctx = canvas.getContext('2d', {alpha: false});
      ctx.fillStyle = 'white';
      ctx.fillRect(0, 0, w, rows);
      ctx.drawImage(bitmap, 0, top * bitmap.height / h, bitmap.width, rows * bitmap.height / h, 0, 0, w, rows);
      const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.88));
      signal.throwIfAborted();
      if (!jpeg || !jpeg.size || jpeg.type !== 'image/jpeg') throw new Error();
      const name = '/I' + images.length;
      const ref = object('<< /Type /XObject /Subtype /Image /Width ' + w + ' /Height ' + rows +
        ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' + jpeg.size +
        ' >>\nstream\n', jpeg, '\nendstream');
      images.push(name + ' ' + ref);
      commands += 'q ' + w / 2 + ' 0 0 ' + rows / 2 + ' 0 ' + (h - top - rows) / 2 + ' cm ' + name + ' Do Q\n';
    }
    const content = object('<< /Length ' + commands.length + ' >>\nstream\n', commands, 'endstream');
    const ref = object('<< /Type /Page /Parent 1 0 R /MediaBox [0 0 ' + w / 2 + ' ' + h / 2 +
      '] /Resources << /XObject << ' + images.join(' ') + ' >> >> /Contents ' + content + ' >>');
    kids.push(ref);
    if (number === page) {
      const y = mode === 'scroll' ? h / 2 * (1 - offset / 10000) : h / 2;
      destination = '[' + ref + ' /FitH ' + y.toFixed(2) + ']';
    }
  }

  try {
    if (typeof id !== 'string' || !/^[a-f0-9]{32}$/.test(id) || !Number.isInteger(pages) || pages < 1 ||
        pages > 512 || !Number.isInteger(page) || page < 1 || page > pages || !Number.isInteger(offset) ||
        offset < 0 || offset > 9999 || !['rtl', 'ltr', 'scroll'].includes(mode)) throw new Error();
    write('%PDF-1.4\n', new Blob([Uint8Array.of(37, 226, 227, 207, 211, 10)]));
    for (let number = 1; number <= pages; number++) {
      signal.throwIfAborted();
      const bitmap = await image(number);
      try {
        await addPage(bitmap, number);
      } finally {
        bitmap.close();
        canvas.width = canvas.height = 1;
      }
      progress(number);
    }
    signal.throwIfAborted();
    offsets[1] = bytes;
    write('1 0 obj\n<< /Type /Pages /Count ' + pages + ' /Kids [' + kids.join(' ') + '] >>\nendobj\n');
    const root = object('<< /Type /Catalog /Pages 1 0 R /PageLayout /OneColumn /OpenAction ' + destination +
      (mode === 'rtl' ? ' /ViewerPreferences << /Direction /R2L >>' : '') + ' >>');
    const xref = bytes;
    write('xref\n0 ' + offsets.length + '\n0000000000 65535 f \n');
    for (const at of offsets.slice(1)) write(String(at).padStart(10, '0') + ' 00000 n \n');
    write('trailer\n<< /Size ' + offsets.length + ' /Root ' + root + ' >>\nstartxref\n' + xref + '\n%%EOF\n');
    return new Blob(parts, {type: 'application/pdf'});
  } catch (error) {
    if (signal.aborted) throw new DOMException('Canceled PDF export.', 'AbortError');
    if (error === tooLarge) throw error;
    throw new Error('Could not make this PDF. Check the connection to your Pi or download the original archive.');
  }
};
