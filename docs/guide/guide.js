// The only changing state is the view of this manual. Nothing is stored or sent.
(() => {
  const get = selector => document.querySelector(selector)
  const all = selector => Array.from(document.querySelectorAll(selector))
  const pages = all('article')
  const frames = all('figure')
  const menu = get('#menu')
  const dialog = get('dialog')
  const pane = get('.pan')
  const wide = matchMedia('(min-width:951px)')
  let current, original, notesOpen = false

  function topics(open) {
    menu.setAttribute('aria-expanded', String(open))
    get('#toc').classList.toggle('open', open)
  }

  function selected(link, active) {
    if (active) link.setAttribute('aria-current', 'step')
    else link.removeAttribute('aria-current')
  }

  function show(hash = location.hash) {
    const key = hash.slice(1)
    const target = frames.find(f => f.id === key || f.closest('article').id === key) || frames[0]
    const article = target.closest('article')
    const newTask = current !== undefined && frames[current].closest('article') !== article
    current = frames.indexOf(target)
    pages.forEach(page => { page.hidden = page !== article })
    frames.forEach(frame => { frame.hidden = frame !== target })
    all('#toc a').forEach(link => selected(link, link.hash === '#' + article.id))
    all('.tools a').forEach(link => selected(link, link.hash === '#' + target.id))
    article.querySelector('details').open = notesOpen
    get('#back').disabled = current === 0
    get('#next').firstChild.textContent = current === frames.length - 1 ? 'Start over ' : 'Next '
    const title = article.querySelector('h2')
    const stage = target.querySelector('h3').textContent
    const count = 'Task ' + article.dataset.number + ' / ' + pages.length
    get('#counter').textContent = count
    get('#announcement').textContent = count + '. ' + title.textContent + '. View ' + stage
    document.title = title.textContent + ' · Home Pi illustrated guide'
    topics(false)
    if ((newTask && document.activeElement.closest('article')) || (!wide.matches && document.activeElement.closest('#toc'))) title.focus({preventScroll:true})
    if (newTask || window.scrollY < 90 || article.getBoundingClientRect().bottom < 100) window.scrollTo(0, 0)
  }

  function navigate(hash) {
    try {
      if (location.hash !== hash) history.pushState(null, '', hash)
    } catch (error) {
      // Some browsers throttle rapid history writes. Keep the drawing usable.
      if (error.name !== 'SecurityError') throw error
    }
    show(hash)
  }

  function move(delta) {
    const frame = frames[current + delta]
    if (frame) navigate('#' + frame.id)
    else if (delta > 0) navigate('#home')
  }

  // A local teaching example of two checks, independent of the Pi and print views.
  const lab = get('#sample')
  const controls = lab.querySelectorAll('input')
  function compare() {
    const [free, age, complete] = controls
    const space = free.valueAsNumber >= 20
    const fresh = age.valueAsNumber <= 36
    const issues = []
    if (!space) issues.push('Free space is below 20%.')
    if (!fresh) issues.push('The last full backup is over 36 hours old.')
    if (!complete.checked) issues.push('The full backup misses a selected service.')
    get('#space-value').textContent = free.value + '%'
    get('#age-value').textContent = age.value + (age.value === '1' ? ' hour' : ' hours')
    get('#verdict').textContent = issues.join(' ') || 'Both example checks pass. Restoration still needs a test.'
  }
  get('#check .notes code').after(lab)
  lab.addEventListener('input', compare)
  compare()

  all('#toc a, .tools a').forEach(link => link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    navigate(link.hash)
  }))
  get('.skip').onclick = event => {
    // Leave the frame bookmark and Back history intact.
    event.preventDefault()
    topics(false)
    frames[current].closest('article').querySelector('h2').focus()
  }
  all('details').forEach(notes => notes.addEventListener('toggle', () => {
    if (!notes.closest('article').hidden) notesOpen = notes.open
  }))
  get('#back').onclick = () => move(-1)
  get('#next').onclick = () => move(1)
  get('#print').onclick = () => window.print()
  menu.onclick = () => topics(menu.getAttribute('aria-expanded') !== 'true')
  wide.addEventListener('change', () => topics(false))

  function openZoom() {
    original = frames[current].querySelector('.art')
    if (!original || !original.firstElementChild || dialog.open) return
    pane.append(original.firstElementChild)
    dialog.showModal()
    pane.focus()
    const [x, y] = original.dataset.detail.split(' ').map(Number)
    const drawing = pane.firstElementChild
    pane.scrollTo(x * drawing.clientWidth / drawing.viewBox.baseVal.width - pane.clientWidth / 2,
                  y * drawing.clientHeight / drawing.viewBox.baseVal.height - pane.clientHeight / 2)
  }

  all('.zoom').forEach(button => { button.onclick = openZoom })
  all('.art').forEach(art => { art.onclick = openZoom })
  get('#close').onclick = () => dialog.close()
  dialog.onclose = () => {
    if (pane.firstElementChild) original.append(pane.firstElementChild)
  }
  window.addEventListener('beforeprint', () => {
    if (dialog.open) {
      original.append(pane.firstElementChild)
      dialog.close()
    }
  })
  document.addEventListener('keydown', event => {
    if (dialog.open || event.target.matches('input') || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey) return
    if (event.key === 'Escape' && get('#toc').classList.contains('open')) {
      topics(false)
      menu.focus()
    } else if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault()
      move(event.key === 'ArrowRight' ? 1 : -1)
    }
  })
  history.scrollRestoration = 'manual'
  window.addEventListener('popstate', () => {
    if (dialog.open) dialog.close()
    show()
  })
  document.documentElement.classList.add('enhanced')
  show()
  window.addEventListener('load', () => window.scrollTo(0, 0))
})()
