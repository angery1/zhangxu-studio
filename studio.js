(() => {
  'use strict';
  const $ = (s, parent = document) => parent.querySelector(s);
  const all = (s, parent = document) => [...parent.querySelectorAll(s)];
  const root = document.documentElement;
  root.classList.remove('no-js');
  const en = root.lang === 'en';
  const t = (zh, english) => en ? english : zh;
  const rootUrl = new URL('.',document.currentScript.src);
  const mediaURL = rel => new URL(rel,rootUrl).href;
  const motion = matchMedia('(prefers-reduced-motion: no-preference)');
  const small = matchMedia('(max-width:800px)');
  const mast = $('#mast');
  const menu = $('.burger');
  const nav = $('#nav');
  const navItems = all('a', nav);
  const setMenu = state => {
    mast.classList.toggle('open', state);
    menu.setAttribute('aria-expanded', String(state));
  };
  menu.addEventListener('click', () => setMenu(!mast.classList.contains('open')));
  for (const link of navItems) link.addEventListener('click', () => {
    if (mast.classList.contains('open')) {
      const heading = $('h2',$(link.hash));
      heading.setAttribute('tabindex','-1');
      heading.focus({preventScroll:true});
    }
  });
  document.addEventListener('click', e => {
    // Keep smooth scrolling on intentional in-page navigation only. Language
    // changes, direct links and dialog focus must land at their target immediately.
    const link = e.target.closest('a[href^="#"]');
    if (link && !e.defaultPrevented && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey) {
      root.classList.add('nav-jump');
      requestAnimationFrame(() => root.classList.remove('nav-jump'));
    }
    if (!menu.contains(e.target) && (!nav.contains(e.target) || e.target.closest('a'))) setMenu(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && mast.classList.contains('open')) {
      setMenu(false);
      menu.focus();
    }
    if (event.key === 'Tab' && mast.classList.contains('open') && document.activeElement === navItems[0] && event.shiftKey) {
      event.preventDefault();
      menu.focus();
      return;
    }
    if (event.key === 'Tab' && mast.classList.contains('open') && document.activeElement === menu && !event.shiftKey) {
      event.preventDefault();
      navItems[0].focus();
    }
  });
  mast.addEventListener('focusout', ev => {
    if (!mast.contains(ev.relatedTarget) && ev.relatedTarget) setMenu(false);
  });
  small.addEventListener('change', () => setMenu(false));
  const sections = navItems.map(a => $(a.hash));
  let scrollPending = false;
  let current = -2;
  function orient() {
    scrollPending = false;
    mast.classList.toggle('raised', window.scrollY > 10);
    const y = Math.min(innerHeight * .36, 310);
    const active = window.scrollY+innerHeight>=root.scrollHeight-4 ? sections.length-1 : sections.findIndex(s => { const b = s.getBoundingClientRect(); return b.top <= y && b.bottom >= y; });
    if (current !== active) {
      navItems.forEach((a, i) => i === active ? a.setAttribute('aria-current','location') : a.removeAttribute('aria-current'));
      current = active;
    }
    const lang = $('.lang');
    const sectionHash = active < 0 ? '' : navItems[active].hash;
    if (lang.hash !== sectionHash) lang.hash = sectionHash;
  }
  function requestOrient() {
    if (!scrollPending) { scrollPending = true; requestAnimationFrame(orient); }
  }
  window.addEventListener('scroll', requestOrient, { passive:true });
  window.addEventListener('resize', requestOrient, { passive:true });
  window.addEventListener('hashchange', requestOrient);
  $('.lang').addEventListener('click', orient);
  orient();
  if ('IntersectionObserver' in window && motion.matches) {
    const inbound = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        entry.target.classList.add('seen');
        inbound.unobserve(entry.target);
      }
    }, { rootMargin: '100px 0px 80px' });
    for (const section of all('.reveal')) inbound.observe(section);
    root.classList.add('can-reveal');
  }
  const hero = $('.hero');
  const sculpture = $('.float');
  const precise = matchMedia('(pointer:fine) and (hover:hover)');
  let pointerFrame = 0;
  function center() {
    cancelAnimationFrame(pointerFrame);
    sculpture.style.removeProperty('transform');
  }
  hero.addEventListener('pointermove', ev => {
    if (!motion.matches || small.matches || !precise.matches || ev.pointerType === 'touch') return;
    cancelAnimationFrame(pointerFrame);
    pointerFrame = requestAnimationFrame(() => {
      const b = hero.getBoundingClientRect();
      const x = ev.clientX / b.width - .5;
      const y = (ev.clientY - b.top) / b.height - .5;
      sculpture.style.transform = 'translate3d(' + (x*18) + 'px,' + (y*13) + 'px,0) rotate(' + (x*1.9) + 'deg)';
    });
  }, { passive:true });
  hero.addEventListener('pointerleave', center);
  motion.addEventListener('change', center);
  small.addEventListener('change',center);
  const viewer = $('#viewer');
  const caption = $('#caption');
  const screen = $('.screen', viewer);
  const zoom = $('.enlarge', viewer);
  const detail = $('#detail');
  const player = $('.player', viewer);
  const video = $('video', viewer);
  const jump = all('button[data-seek]', viewer);
  const error = $('.film-error', viewer);
  let invoker = null;
  const focusAreas = {symbol:[.852,.375], 'image-math':[.852,.38], vector:[.852,.4],ask:[.85,.38],measurement:[.46,.25],studio:[.51,.48],renumber:[.755,.454],'focus-links':[.42,.38]};
  function centerDetail(rx,ry) {
    screen.scrollLeft = Math.max(0,rx * detail.clientWidth - screen.clientWidth/2);
    screen.scrollTop = Math.max(0,ry * detail.clientHeight - screen.clientHeight/2);
  }
  function setZoom(large) {
    screen.classList.toggle('full', large);
    zoom.setAttribute('aria-pressed', String(large));
    zoom.textContent = large ? t('看全图','Fit image') : t('放大细节','Zoom in');
    screen.scrollTop = screen.scrollLeft = 0;
    if (large) {
      const id = detail.src.split('/').pop().split('.')[0];
      const [x,y] = focusAreas[id] || [.5,.5];
      centerDetail(x,y);
    }
  }
  function openViewer(from, film) {
    if (viewer.open) return;
    invoker = from;
    viewer.classList.toggle('show-film',film);
    // Freeze any outstanding momentum before the lightbox takes focus.
    window.scrollTo({top:window.scrollY, behavior:'instant'});
    screen.hidden = zoom.hidden = film;
    player.hidden = !film;
    if (film) caption.textContent = t('章序 Studio · 88 秒演示','ZhangXu Studio · 88-second demo');
    else {
      caption.textContent = detail.alt = $('img',from).alt;
      detail.src = from.href;
      setZoom(false);
    }
    viewer.showModal();
    viewer.scrollTop = 0;
    if (!film && innerWidth <= 740) {
      const selected = from;
      detail.decode().then(()=>{if (invoker===selected && viewer.open) setZoom(true);}).catch(()=>{});
    }
  }
  function closeViewer() {
    closeMovie();
    detail.removeAttribute('src');
    if (invoker?.isConnected) invoker.focus({ preventScroll:true });
    invoker = null;
    orient();
  }
  // The public static host may return 200 for a Range request. Use short,
  // independently seekable fMP4 groups without downloading the full film.
  const startTimes = [0,1.9667,4.2333,8,11.7667,15.9667,19.9,23.8667,26.0667,27.9333,32,34,35.5,40.0333,44,48,51.9667,54.1667,56,60,63.9667,67.9333,71.9,75.7667,78.0333,79.9667,83.9];
  const mime = 'video/mp4; codecs="avc1.640029, mp4a.40.2"';
  const fullFilm = mediaURL('film/zhangxu.mp4');
  const stateText = $('.film-state',player);
  let movie;
  function buffering(yes) {
    if (stateText) stateText.hidden = !yes;
    player.classList.toggle('buffering',yes);
  }
  function closeMovie() {
    const m = movie;
    movie = null;
    if (!m) return;
    m.life.abort();
    m.requests.forEach(req=>req.abort());
    video.pause();
    video.removeAttribute('src');
    video.load();
    if (m.url) URL.revokeObjectURL(m.url);
    buffering(false);
  }
  function resume() {
    const m = movie;
    const attempt = video.play();
    if (attempt) attempt.catch(e=>{
      if (m!==movie || e.name==='AbortError') return;
      if (e.name==='NotAllowedError') { buffering(false); return; }
      if (!video.error) { buffering(false); error.hidden=false; }
    });
  }
  function fail(m) {
    if (movie!==m) return;
    const pos = m.to ?? video.currentTime;
    if (!m.fallback) {
      closeMovie();
      startMovie(pos,true);
    } else {
      closeMovie();
      error.hidden=false;
    }
  }
  function startMovie(time, fallback=false) {
    const m = movie = {
      to:time, fallback, life:new AbortController(),
      requests:new Map(), queued:new Map(), loaded:new Set()
    };
    const live = () => movie===m;
    const watch = (el,name,fn,once=false) => el.addEventListener(name,fn,{signal:m.life.signal,once});
    video.poster=video.dataset.poster;
    buffering(true);
    watch(video,'error',()=>{if(video.error)fail(m)});
    watch(video,'waiting',()=>buffering(true));
    for (const name of ['playing','canplay','ended']) watch(video,name,()=>buffering(false));
    const position=()=>{
      if (!live() || video.readyState<1 || m.to==null) return;
      const target=m.to;
      m.to=null;
      if(Math.abs(video.currentTime-target)>.01) video.currentTime=target;
    };
    watch(video,'loadedmetadata',position);
    if (fallback) {
      // Keep seeking available on older browsers, even on a host without ranges.
      fetch(fullFilm,{signal:m.life.signal}).then(r=>{
        if(!r.ok) throw Error('film');
        return r.blob();
      }).then(blob=>{
        if(!live())return;
        video.src = m.url = URL.createObjectURL(blob);
        video.currentTime = m.to;
        resume();
      }).catch(()=>fail(m));
      return;
    }
    const Media = window.MediaSource || window.ManagedMediaSource;
    if (!Media?.isTypeSupported?.(mime)) { fail(m); return; }
    const source = new Media();
    const last = startTimes.length-1;
    let buffer;
    let pending = -1;
    function segmentAt(sec) {
      for(let i=last;i>0;i--)if(sec>=startTimes[i])return i;
      return 0;
    }
    function load(i, retry=0) {
      const req = new AbortController();
      m.requests.set(i,req);
      fetch(mediaURL('film/cuts/p'+String(i).padStart(2,'0')+'.mp4'),{signal:req.signal}).then(r=>{
        if (!r.ok)throw Error('fragment');
        return r.arrayBuffer();
      }).then(data=>{
        if (!live() || req.signal.aborted) return;
        m.requests.delete(i);
        m.queued.set(i,data);
        pump();
      }).catch(()=>{
        if (!live() || req.signal.aborted)return;
        m.requests.delete(i);
        if (retry<2) load(i,retry+1);
        else fail(m);
      });
    }
    function pump() {
      if(!live()||!buffer||source.readyState==='closed')return;
      const i = segmentAt(m.to ?? video.currentTime);
      // Give a new seek priority. Keep the next two groups available for playback.
      const end = Math.min(last, i+(video.paused?0:2));
      for(const [k,req] of m.requests) {
        if(k<i || k>end) {req.abort();m.requests.delete(k)}
      }
      for (const k of m.queued.keys()) if(k<i || k>end)m.queued.delete(k);
      const order = [i];
      for(let k=i+1;k<=end;k++)order.push(k);
      for(const k of order) {
        if(m.loaded.has(k)||pending===k||m.queued.has(k)||m.requests.has(k))continue;
        // Transfer the piece at the playhead first. Buffer ahead in order
        // so a future piece never competes with the one being watched.
        if(!m.requests.size) load(k);
      }
      if(buffer.updating || pending!==-1)return;
      for (const k of order) {
        if(m.loaded.has(k))continue;
        if(!m.queued.has(k))return;
        pending=k;
        try {
          buffer.appendBuffer(m.queued.get(k));
          m.queued.delete(k);
        } catch {fail(m)}
        return;
      }
      if(i===last&&source.readyState==='open') {
        try { source.endOfStream(); } catch { /* allow any final update to finish */ }
      }
    }
    m.pump=pump;
    watch(source,'sourceopen',()=>{
      if(!live())return;
      try {
        buffer=source.addSourceBuffer(mime);
        source.duration=88;
        watch(buffer,'error',()=>fail(m));
        watch(buffer,'updateend',()=>{
          if(pending>=0) m.loaded.add(pending);
          pending=-1;
          pump();
        });
        for (const name of ['seeking','timeupdate','play','waiting']) watch(video,name,pump);
        pump();
      } catch { fail(m); }
    },true);
    if(window.ManagedMediaSource && Media===window.ManagedMediaSource) video.disableRemotePlayback=true;
    video.src=m.url=URL.createObjectURL(source);
    video.currentTime=time;
    resume();
  }
  function playAt(time) {
    error.hidden=true;
    if (!movie) {startMovie(time);return}
    movie.to=video.readyState>=1 ? null : time;
    if (video.hasAttribute('src')) {
      video.currentTime=time;
      movie.pump?.();
      resume();
    }
  }
  function highlightTime() {
    const pos = video.currentTime;
    jump.forEach((el, i) => {
      if (pos >= +el.dataset.seek && (i === jump.length-1 || pos < +jump[i+1].dataset.seek)) el.setAttribute('aria-current','time');
      else el.removeAttribute('aria-current');
    });
  }
  if (typeof viewer.showModal === 'function') {
    for (const a of all('[data-expand],[data-film]')) a.addEventListener('click',ev=>{
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
      ev.preventDefault();
      const film = a.hasAttribute('data-film');
      openViewer(a,film);
      if (film) playAt(+a.dataset.film);
    });
    for (const el of jump) el.addEventListener('click', () => playAt(+el.dataset.seek));
    video.addEventListener('timeupdate',highlightTime);
    $('.dismiss',viewer).addEventListener('click',()=>viewer.close());
    viewer.addEventListener('click',e=>{ if (e.target === viewer) viewer.close(); });
    viewer.addEventListener('close', closeViewer);
    zoom.addEventListener('click',()=>setZoom(!screen.classList.contains('full')));
    detail.addEventListener('click',ev=>{
      const b = detail.getBoundingClientRect();
      const large = !screen.classList.contains('full');
      setZoom(large);
      if (large) {
        centerDetail((ev.clientX-b.left)/b.width,(ev.clientY-b.top)/b.height);
      }
    });
  }

  // Retry the same local asset once after a transient network failure.
  for (const img of all('img[src]')) {
    const retry = () => {
      img.removeEventListener('error',retry);
      const source = img.currentSrc || img.src;
      if (!source) return;
      img.removeAttribute('srcset');
      img.src = source;
    };
    if (img.complete && !img.naturalWidth) retry();
    else img.addEventListener('error',retry,{once:true});
  }

  // Fetch the selected UI only. A late image must never replace a newer choice.
  for (const group of all('.switcher')) {
    const choices = all('button[data-image]',group);
    const labels = all('.captions p',group);
    const frame = $('.frame',group);
    const main = $('img',frame);
    let requested = 0;
    let visible = 0;
    let retryChoice = null;
    const note = document.createElement('span');
    note.className='frame-note';
    note.setAttribute('role','status');
    frame.append(note);
    frame.addEventListener('click',ev=>{
      if (ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.altKey) return;
      if (retryChoice || frame.classList.contains('busy')) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        retryChoice?.click();
      }
    },true);
    function select(i) {
      choices.forEach((e,k)=>e.setAttribute('aria-pressed',String(i===k)));
      labels.forEach((p,k)=>p.hidden=i!==k);
    }
    choices.forEach((button,i)=>{
      button.addEventListener('click',()=>{
        const seq = ++requested;
        select(i);
        retryChoice=null;
        note.textContent='';
        frame.classList.remove('swapped');
        if (i === visible && main.naturalWidth) { frame.classList.remove('busy'); frame.removeAttribute('aria-busy'); return; }
        frame.classList.add('busy');
        frame.setAttribute('aria-busy','true');
        note.textContent=t('正在加载界面…','Loading screenshot…');
        const next = new Image();
        let retried=false;
        next.onload = () => {
          if (seq !== requested) return;
          note.textContent='';
          visible = i;
          main.alt = button.dataset.alt;
          main.src = frame.href = next.src;
          frame.classList.remove('busy');
          frame.removeAttribute('aria-busy');
          frame.classList.add('swapped');
        };
        next.onerror = () => {
          if (seq !== requested) return;
          if (!retried) {
            retried=true;
            next.src=mediaURL('art/'+button.dataset.image+'.webp?retry=1');
            return;
          }
          retryChoice=button;
          note.textContent=t('界面加载失败，点击重试','Screenshot unavailable. Click to retry.');
          select(visible);
          frame.classList.remove('busy');
          frame.removeAttribute('aria-busy');
        };
        next.src = mediaURL('art/'+button.dataset.image+'.webp');
      });
      button.addEventListener('keydown', e => {
        if (!['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End'].includes(e.key)) return;
        e.preventDefault();
        const move = ['ArrowRight','ArrowDown'].includes(e.key) ? 1 : -1;
        const k = e.key === 'Home' ? 0 : e.key === 'End' ? choices.length-1 : (i+choices.length+move)%choices.length;
        choices[k].focus();
        choices[k].click();
      });
    });
  }
  const wipe = $('#wipe');
  const comp = $('.comparison');
  const modes = all('[data-wipe]');
  function split() {
    const value = +wipe.value;
    comp.style.setProperty('--split',value+'%');
    comp.classList.toggle('edge',value===0 || value===100);
    modes.forEach((item,i)=>item.setAttribute('aria-pressed',String((i===1 && value>0 && value<100) || +item.dataset.wipe===value)));
    wipe.setAttribute('aria-valuetext',t('常规排版 '+value+'%，收紧空行 '+(100-value)+'%',value+'% standard, '+(100-value)+'% compact'));
  }
  wipe.addEventListener('input',split);
  for (const m of modes) m.addEventListener('click',()=>{wipe.value=m.dataset.wipe;split();});
  split();
  const toggle = $('.toggle-ref');
  const pair = $('.cite-pair');
  toggle.addEventListener('click',()=>{
    const apply = toggle.getAttribute('aria-pressed') === 'false';
    toggle.setAttribute('aria-pressed',String(apply));
    pair.classList.remove('pulse');
    pair.classList.toggle('old',!apply);
    all('mark',pair).forEach(mark => mark.textContent = t('表','Table ') + (apply?'3-7':'3-12'));
    requestAnimationFrame(()=>pair.classList.add('pulse'));
  });
  const digest = $('#digest');
  $('#show-digest').addEventListener('click',ev=>{
    digest.hidden = !digest.hidden;
    ev.currentTarget.setAttribute('aria-expanded',String(!digest.hidden));
    ev.currentTarget.textContent = digest.hidden ? t('查看 SHA-256','Show SHA-256') : t('收起 SHA-256','Hide SHA-256');
  });
  let copyReset = null;
  $('button',digest).addEventListener('click',async()=>{
    const code = $('code',digest);
    const label = $('span', digest);
    try {
      await navigator.clipboard.writeText(code.textContent);
      label.textContent=t('已复制','Copied');
    } catch {
      const selection = getSelection();
      selection.removeAllRanges();
      const range=document.createRange();
      range.selectNodeContents(code);
      selection.addRange(range);
      label.textContent=t('请复制选中的校验值','Copy selected checksum');
    }
    clearTimeout(copyReset);
    copyReset=setTimeout(()=>label.textContent=t('复制','Copy'),3000);
  });
})();
