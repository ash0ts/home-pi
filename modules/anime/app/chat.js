'use strict';

// Chat is an optional action, never an automatic summary of the current screen.
(() => {
  const launch = $('#chat');
  let config, checking = false;
  async function refresh() {
    if (checking || document.hidden || dialog.open) return;
    checking = true;
    try {
      const result = await readJSON('./chat');
      config = result.ok && result.data.available ? result.data : null;
    } catch {
      config = null;
    } finally {
      launch.hidden = !config;
      checking = false;
    }
  }
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('hashchange', refresh);
  refresh();
  launch.onclick = () => {
    if (writing || !config) return;
    const nonce = config.nonce;
    const transcript = el('div', null, 'conversation');
    transcript.setAttribute('role', 'log');
    const status = el('small', '', 'muted');
    status.setAttribute('role', 'status');
    const form = el('form');
    const input = Object.assign(el('textarea'), {rows: 3, required: true, maxLength: 1000,
      placeholder: 'Ask a question…', autocomplete: 'off', spellcheck: false});
    input.setAttribute('aria-label', 'Message');
    const send = el('button', 'Send', 'primary');
    let request, turns = [];
    function clear() {
      request?.abort();
      request = null;
      turns = [];
      input.value = '';
      send.disabled = input.disabled = false;
      transcript.replaceChildren();
      status.textContent = '';
    }
    form.append(input, status, send, button('Clear chat', clear, 'secondary'));
    form.onsubmit = async event => {
      event.preventDefault();
      if (request || !input.value.trim()) return;
      const current = {role: 'user', content: input.value.trim()};
      const size = row => new TextEncoder().encode(row.content).length;
      if (size(current) > 1300) {
        status.textContent = 'Shorten the message for this small model.';
        return;
      }
      const messages = [current];
      for (let i = turns.length - 2; i >= 0 && messages.length < 5; i -= 2) {
        const pair = turns.slice(i, i + 2);
        if ([...pair, ...messages].reduce((sum, row) => sum + size(row), 0) > 1300) break;
        messages.unshift(...pair);
      }
      const controller = request = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 85000);
      send.disabled = input.disabled = true;
      status.textContent = 'Waiting for your Pi…';
      try {
        const response = await fetch('./chat', {method: 'POST', cache: 'no-store', mode: 'same-origin',
          redirect: 'error', headers: {'Content-Type': 'application/json', 'X-Home-Pi': nonce},
          body: JSON.stringify({messages}), signal: controller.signal});
        const data = await response.json();
        if (request !== controller) return;
        if (!response.ok) {
          status.textContent = data.error || 'Reopen Library and try again.';
          return;
        }
        turns = [...messages, {role: 'assistant', content: data.answer}].slice(-4);
        transcript.append(el('strong', 'You'), el('p', current.content),
          el('strong', 'Pi · Qwen 0.5B'), el('p', data.answer));
        transcript.scrollTop = transcript.scrollHeight;
        input.value = '';
        status.textContent = (data.truncated ? 'Reply cut short. ' : '') +
          'Used ' + (messages.length - 1) / 2 + ' previous exchanges.';
      } catch {
        if (request === controller) status.textContent = 'No answer received. Check your private connection and try again.';
      } finally {
        clearTimeout(timeout);
        if (request === controller) {
          request = null;
          send.disabled = input.disabled = false;
        }
      }
    };
    openDialog('Private chat', el('p', 'A small model on your Pi. It can make mistakes. It sees only this chat and up to two recent exchanges. Close to clear.', 'muted'), transcript, form);
    window.addEventListener('pagehide', clear);
    dialog.addEventListener('close', () => {
      window.removeEventListener('pagehide', clear);
      clear();
    }, {once: true});
    input.focus();
  };
})();
