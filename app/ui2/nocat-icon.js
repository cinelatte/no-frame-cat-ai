/*!
 * NoCat 움직이는 아이콘 — NO FRAME CAT 위쪽 막대용 (받은 빨간 선·흰 선 파일 두 개를 하나로 합침)
 * 쓰는 법:
 *   var cat = NoCatIcon.mount(document.getElementById('appIcon'), { theme: 'dark', color: 'red' });   // color: 'red' | 'white'
 *   cat.setColor('white') / NoCatIcon.setColor('red')  // 선 색 바꾸기
 *   cat.setBusy(true);   // 작업 중(불러오기·저장 등): 큰 동작을 쉬지 않고 차례로 재생
 *   cat.setBusy(false);  // 평소: 2초마다 양쪽 귀 번갈아 쫑긋, 10초마다 큰 동작 하나
 *   cat.setTheme('light');  // 밝은 테마 ('dark' | 'light')
 *   NoCatIcon.setBusy(true) / NoCatIcon.setTheme('dark')  // 화면의 모든 노캣 아이콘에 한 번에 적용
 * 큰 동작 순서: 빠이빠이(처음) → 만세 기지개 → 꾸벅 졸기 → 도리도리 → 통통 점프 → 고개 갸웃 → 빠이빠이 …
 * 아이콘을 클릭하면 멈추고, 다시 클릭하면 이어서 움직입니다 (cat.pause() / cat.resume() / cat.toggle()).
 * 마스크·앞발 안쪽 색은 테마에 맞춰 바뀌며, 막대 색이 다르면 컨테이너에 CSS 변수 --nc-bg 로 지정하면 됩니다.
 */
(function(){
  'use strict';
  var LINES = { red: { dark: '#EE2B3F', light: '#EE2B3F' },      /* 받은 빨간 선 파일 그대로 */
               white: { dark: '#e9e9ec', light: '#5a5d66' } };   /* 받은 흰 선 파일 그대로 */
  var FILL = { dark: '#1b1c20', light: '#ffffff' };
  var VB = [66, 40, 168, 168], BIG_EVERY = 10000, EAR_EVERY = 2000, ORDER = ['cheer', 'doze', 'shake', 'hop', 'tilt', 'wave'];
  var REST_L = 'translate(124px,190px)', REST_R = 'translate(176px,190px)';
  var all = [];

  function svgMarkup(){
    var F = 'style="fill:var(--nc-fill)"';
    var paw = function(c, rest){ return '<g class="' + c + '" style="transform:' + rest + '"><path class="aO" d="M-3 0 L3 0" stroke-width="28.4"/><path class="aI" d="M-3 0 L3 0" style="stroke:var(--nc-fill)" stroke-width="18"/></g>'; };
    return '<svg viewBox="' + VB.join(' ') + '" width="100%" height="100%" role="img" aria-label="NO FRAME CAT" style="display:block;overflow:visible">' +
      '<g fill="none" style="stroke:var(--nc-line)" stroke-linecap="round" stroke-linejoin="round" stroke-width="5.2">' +
      '<g class="face" style="transform-origin:150px 188px">' +
        '<path class="earL" style="transform-origin:96px 84px;fill:var(--nc-face)" d="M86 96 L80 44 L130 62"/>' +
        '<path class="earR" style="transform-origin:204px 84px;fill:var(--nc-face)" d="M214 96 L220 44 L170 62"/>' +
        '<path style="fill:var(--nc-face)" d="M76 124 C72 78 108 54 150 54 C192 54 228 78 224 124 C222 168 190 188 150 188 C110 188 78 168 76 124 Z"/>' +
        '<g transform="translate(116 70) rotate(-28)"><rect x="-17" y="-7" width="34" height="14" rx="7" style="fill:var(--nc-face)"/><path d="M-5 -7 V7 M5 -7 V7" stroke-width="3.3"/></g>' +
        '<g class="eyes" style="transform-origin:150px 112px"><circle cx="122" cy="112" r="7" style="fill:var(--nc-line)" stroke="none"/><circle cx="178" cy="112" r="7" style="fill:var(--nc-line)" stroke="none"/></g>' +
        '<g class="eyesC" style="opacity:0"><path d="M113 112 H131 M169 112 H187"/></g>' +
        '<path class="brL" style="transform-origin:132px 102px" d="M108 97 L132 102" stroke-width="4.4"/>' +
        '<path class="brR" style="transform-origin:168px 102px" d="M192 97 L168 102" stroke-width="4.4"/>' +
        '<g class="mask">' +
          '<path d="M100 126 H200 V172 H100 Z" ' + F + '/>' +
          '<path d="M100 140 H200 M100 158 H200" stroke-width="2.7" opacity=".5"/>' +
          '<path d="M118 164 V134 L136 164 V134"/><ellipse cx="166" cy="149" rx="12" ry="15"/>' +
          '<path d="M100 130 L74 122 M200 130 L226 122" stroke-width="4.1"/>' +
        '</g>' +
        paw('pawL', REST_L) + paw('pawR', REST_R) +
        '<g class="zz" style="opacity:0" stroke-width="4.6"><path class="z1" d="M196 66 H210 L196 80 H210"/><path class="z2" d="M214 40 H224 L214 50 H224"/></g>' +
      '</g></g></svg>';
  }
  var T = function(x, y, extra){ return 'translate(' + x + 'px,' + y + 'px)' + (extra || ''); };

  function Cat(el, opt){
    opt = opt || {};
    this.color = LINES[opt.color] ? opt.color : 'red';
    this.el = el; el.innerHTML = svgMarkup(); el.style.cursor = 'pointer';
    var q = function(s){ return el.querySelector(s); };
    this.p = { zz: q('.zz'), aOL: q('.pawL .aO'), aIL: q('.pawL .aI'), face: q('.face'), earL: q('.earL'), earR: q('.earR'), eyes: q('.eyes'), eyesC: q('.eyesC'), brL: q('.brL'), brR: q('.brR'), mask: q('.mask'),
               pawL: q('.pawL'), pawR: q('.pawR'), aOR: q('.pawR .aO'), aIR: q('.pawR .aI') };
    this.anims = []; this.timers = []; this.paused = false; this.busyMode = false; this.k = 0; this.playing = false;
    var self = this; this._click = function(){ self.toggle(); }; el.addEventListener('click', this._click);
    this.setTheme(opt.theme || 'dark');
    this.fitLines(); this._ro = window.ResizeObserver ? new ResizeObserver(function(){ self.fitLines(); }) : null; if (this._ro) this._ro.observe(el);
    this.busyMode = !!opt.busy;
    this.start();
  }
  /* 편집기 윗막대(48px)처럼 작게 그릴 때 선이 화면에서 약 1.9픽셀은 되게 굵힌다 (얇으면 깨져 보임).
     크게 그리거나 고해상도 화면에서는 받은 파일의 굵기 그대로 */
  Cat.prototype.fitLines = function(){
    var w = this.el.getBoundingClientRect().width || 40, dpr = window.devicePixelRatio || 1;
    var k = Math.max(1, Math.min(2.2, 1.9 / (5.2 * w * dpr / VB[2])));
    if (this._k === k) return; this._k = k;
    [].forEach.call(this.el.querySelectorAll('[stroke-width]'), function(n){
      if (!n.hasAttribute('data-sw')) n.setAttribute('data-sw', n.getAttribute('stroke-width'));
      var b = parseFloat(n.getAttribute('data-sw'));
      if (n.classList.contains('aI')) n.setAttribute('stroke-width', (28.4 - 10.4 * k).toFixed(2));
      else if (n.classList.contains('aO')) n.setAttribute('stroke-width', b);
      else n.setAttribute('stroke-width', (b * k).toFixed(2));
    });
  };
  Cat.prototype.setTheme = function(t){
    this.theme = t === 'light' ? 'light' : 'dark';
    this.el.style.setProperty('--nc-line', LINES[this.color][this.theme]);
    // 빨간 선 노캣은 선 안을 흰색으로 채운다 (얼굴·귀·마스크·반창고·앞발). 흰 선 노캣은 예전처럼 속을 비움(바탕색)
    var face = this.color === 'red' ? '#ffffff' : 'none';
    this.el.style.setProperty('--nc-face', face);
    this.el.style.setProperty('--nc-fill', this.color === 'red' ? '#ffffff' : 'var(--nc-bg, ' + FILL[this.theme] + ')');
  };
  Cat.prototype.setColor = function(c){ this.color = LINES[c] ? c : 'red'; this.setTheme(this.theme); };
  Cat.prototype.an = function(part, frames, opt){
    var self = this, a = this.p[part].animate(frames, opt);
    this.anims.push(a); a.onfinish = function(){ self.anims = self.anims.filter(function(x){ return x !== a; }); };
    return a;
  };
  Cat.prototype.later = function(fn, ms){ var t = setTimeout(fn, ms); this.timers.push(t); };
  Cat.prototype.clearAll = function(){ this.timers.forEach(clearTimeout); this.timers = []; this.anims.forEach(function(a){ a.cancel(); }); this.anims = []; this.playing = false; };
  Cat.prototype.blink = function(delay){ this.an('eyes', [{ transform: 'scaleY(1)' }, { transform: 'scaleY(.12)', offset: .45 }, { transform: 'scaleY(1)' }], { duration: 180, delay: delay || 0 }); };

  /* ---- ear twitch: left and right ears take turns ---- */
  Cat.prototype.ear = function(){
    var ear = this.earSide ? 'earR' : 'earL', sg = this.earSide ? 1 : -1; this.earSide = !this.earSide;
    this.an(ear, [{ transform: 'rotate(0)' }, { transform: 'rotate(' + (16 * sg) + 'deg)', offset: .2 }, { transform: 'rotate(0)', offset: .45 }, { transform: 'rotate(' + (10 * sg) + 'deg)', offset: .65 }, { transform: 'rotate(0)' }], { duration: 520, easing: 'ease-in-out' });
    return 600;
  };
  /* ---- bye-bye: the right paw climbs the face line, stretches into a long arm and waves ---- */
  Cat.prototype.wave = function(){
    var G = function(x, y, a){ return T(x, y, ' rotate(' + a + 'deg)'); };
    var D = function(len){ return len ? 'path("M0 0 L0 ' + (-len) + '")' : 'path("M-3 0 L3 0")'; };
    var g = [{ transform: G(176, 190, 0) }, { transform: G(200, 181, 40), offset: .08 }, { transform: G(214, 160, 32), offset: .16, easing: 'cubic-bezier(.2,1.4,.4,1)' }];
    var d = [{ d: D(0) }, { d: D(12), offset: .08 }, { d: D(46), offset: .16, easing: 'cubic-bezier(.2,1.4,.4,1)' }];
    [14, 50, 14, 50, 14, 44].forEach(function(a, i){ g.push({ transform: G(214, 160, a), offset: .22 + i * .1, easing: 'ease-in-out' }); });
    g.push({ transform: G(214, 160, 32), offset: .84, easing: 'ease-in' }, { transform: G(200, 181, 40), offset: .92 }, { transform: G(176, 190, 0) });
    d.push({ d: D(46), offset: .84, easing: 'ease-in' }, { d: D(12), offset: .92 }, { d: D(0) });
    this.an('pawR', g, { duration: 2700 }); this.an('aOR', d, { duration: 2700 }); this.an('aIR', d, { duration: 2700 });
    this.an('face', [{ transform: 'rotate(0)' }, { transform: 'rotate(-4deg)', offset: .2 }, { transform: 'rotate(-4deg)', offset: .78 }, { transform: 'rotate(0)' }], { duration: 2700, easing: 'ease-in-out' });
    this.blink(1500); return 2800;
  };
  /* ---- head tilt ---- */
  Cat.prototype.tilt = function(){
    this.an('face', [{ transform: 'rotate(0) translateY(0) scale(1,1)' }, { transform: 'rotate(-10deg)', offset: .22, easing: 'ease-in-out' }, { transform: 'rotate(9deg)', offset: .52, easing: 'ease-in-out' },
      { transform: 'rotate(0) translateY(-8px) scale(1,1)', offset: .7, easing: 'ease-in' }, { transform: 'rotate(0) translateY(0) scale(1.07,.9)', offset: .8, easing: 'ease-out' },
      { transform: 'rotate(0) translateY(0) scale(.97,1.03)', offset: .9 }, { transform: 'rotate(0) translateY(0) scale(1,1)' }], { duration: 1900 });
    this.blink(1500); return 2000;
  };
  var D = function(len){ return len ? 'path("M0 0 L0 ' + (-len) + '")' : 'path("M-3 0 L3 0")'; };
  /* ---- cheer: both arms stretch straight up and sway left-right 3 times ---- */
  Cat.prototype.cheer = function(){
    var G = function(x, y, a){ return T(x, y, ' rotate(' + a + 'deg)'); };
    var L = [{ transform: G(124, 190, 0) }, { transform: G(92, 168, -30), offset: .08 }, { transform: G(82, 140, -12), offset: .16, easing: 'cubic-bezier(.2,1.4,.4,1)' }];
    var Rr = [{ transform: G(176, 190, 0) }, { transform: G(208, 168, 30), offset: .08 }, { transform: G(218, 140, 12), offset: .16, easing: 'cubic-bezier(.2,1.4,.4,1)' }];
    var F = [{ transform: 'translateY(0) rotate(0) scale(1,1)' }, { transform: 'translateY(-6px) rotate(0) scale(.96,1.07)', offset: .16 }];
    [-1, 1, -1, 1, -1, 1].forEach(function(sg, i){ var o = .24 + i * .095;
      L.push({ transform: G(82, 140, -12 + 18 * sg), offset: o, easing: 'ease-in-out' }); Rr.push({ transform: G(218, 140, 12 + 18 * sg), offset: o, easing: 'ease-in-out' });
      F.push({ transform: 'translateY(-6px) rotate(' + (5 * sg) + 'deg) scale(.96,1.07)', offset: o, easing: 'ease-in-out' }); });
    L.push({ transform: G(82, 140, -12), offset: .84 }, { transform: G(92, 168, -30), offset: .92 }, { transform: G(124, 190, 0) });
    Rr.push({ transform: G(218, 140, 12), offset: .84 }, { transform: G(208, 168, 30), offset: .92 }, { transform: G(176, 190, 0) });
    F.push({ transform: 'translateY(-6px) rotate(0) scale(.96,1.07)', offset: .84 }, { transform: 'translateY(2px) rotate(0) scale(1.05,.94)', offset: .93 }, { transform: 'translateY(0) rotate(0) scale(1,1)' });
    var dd = [{ d: D(0) }, { d: D(16), offset: .08 }, { d: D(52), offset: .16, easing: 'cubic-bezier(.2,1.4,.4,1)' }, { d: D(52), offset: .84 }, { d: D(16), offset: .92 }, { d: D(0) }];
    this.an('pawL', L, { duration: 3000 }); this.an('pawR', Rr, { duration: 3000 });
    ['aOL', 'aIL', 'aOR', 'aIR'].forEach(function(n){ this.an(n, dd, { duration: 3000 }); }, this);
    this.an('face', F, { duration: 3000 });
    return 3100;
  };
  /* ---- doze: eyes shut, head nods down twice, z's float up, then jolts awake ---- */
  Cat.prototype.doze = function(){
    var dur = 4200;
    var shut = [{ opacity: 1 }, { opacity: 1, offset: .08 }, { opacity: 0, offset: .1 }, { opacity: 0, offset: .74 }, { opacity: 1, offset: .76 }, { opacity: 1 }];
    this.an('eyes', shut, { duration: dur });
    this.an('eyesC', shut.map(function(f){ return { opacity: 1 - f.opacity, offset: f.offset }; }), { duration: dur });
    this.an('face', [
      { transform: 'translateY(0) rotate(0) scale(1,1)' },
      { transform: 'translateY(8px) rotate(-5deg) scale(1.02,.95)', offset: .3, easing: 'ease-in-out' },
      { transform: 'translateY(3px) rotate(-2deg) scale(1,1)', offset: .4, easing: 'ease-in-out' },
      { transform: 'translateY(13px) rotate(-8deg) scale(1.03,.93)', offset: .72, easing: 'ease-in' },
      { transform: 'translateY(-18px) rotate(4deg) scale(.95,1.08)', offset: .8, easing: 'ease-out' },
      { transform: 'translateY(3px) rotate(0) scale(1.06,.93)', offset: .88, easing: 'ease-in-out' },
      { transform: 'translateY(0) rotate(0) scale(1,1)' }], { duration: dur });
    this.an('zz', [{ opacity: 0, transform: 'translate(0px,10px)' }, { opacity: 0, transform: 'translate(0px,10px)', offset: .12 }, { opacity: 1, transform: 'translate(0px,0px)', offset: .25 }, { opacity: 1, transform: 'translate(4px,-8px)', offset: .7 }, { opacity: 0, transform: 'translate(6px,-12px)', offset: .75 }, { opacity: 0, transform: 'translate(0px,10px)' }], { duration: dur });
    var ear = function(d){ return [{ transform: 'rotate(0)' }, { transform: 'rotate(0)', offset: .74 }, { transform: 'rotate(' + d + 'deg)', offset: .8 }, { transform: 'rotate(' + (-d / 2) + 'deg)', offset: .87 }, { transform: 'rotate(0)', offset: .93 }, { transform: 'rotate(0)' }]; };
    this.an('earL', ear(-16), { duration: dur }); this.an('earR', ear(16), { duration: dur });
    return dur + 100;
  };
  /* ---- shake: "NO!" head shake ---- */
  Cat.prototype.shake = function(){
    var F = [{ transform: 'translateX(0) rotate(0)' }];
    [-1, 1, -1, 1, -1, 1].forEach(function(sg, i){ F.push({ transform: 'translateX(' + (5 * sg) + 'px) rotate(' + (14 * sg) + 'deg)', offset: .08 + i * .14, easing: 'ease-in-out' }); });
    F.push({ transform: 'translateX(0) rotate(0)' });
    this.an('face', F, { duration: 1700 });
    this.an('brL', [{ transform: 'rotate(0)' }, { transform: 'rotate(18deg)', offset: .1 }, { transform: 'rotate(18deg)', offset: .9 }, { transform: 'rotate(0)' }], { duration: 1700 });
    this.an('brR', [{ transform: 'rotate(0)' }, { transform: 'rotate(-18deg)', offset: .1 }, { transform: 'rotate(-18deg)', offset: .9 }, { transform: 'rotate(0)' }], { duration: 1700 });
    return 1800;
  };
  /* ---- hop: three bouncy jumps ---- */
  Cat.prototype.hop = function(){
    var F = [{ transform: 'translateY(0) scale(1,1)' }];
    [0, 1, 2].forEach(function(i){ var o = i * .3;
      F.push({ transform: 'translateY(2px) scale(1.08,.9)', offset: o + .06, easing: 'ease-out' }, { transform: 'translateY(' + (i === 2 ? -22 : -16) + 'px) scale(.95,1.06)', offset: o + .17, easing: 'ease-in' }, { transform: 'translateY(0) scale(1.1,.88)', offset: o + .27, easing: 'ease-out' }); });
    F.push({ transform: 'translateY(0) scale(1,1)' });
    this.an('face', F, { duration: 2200 });
    return 2300;
  };
  /* ---- scheduling ---- */
  Cat.prototype.play = function(k){ var self = this; this.anims.forEach(function(a){ a.cancel(); }); this.anims = []; this.playing = true; var d = this[k](); this.later(function(){ self.playing = false; if (self.busyMode && !self.paused) self.busyNext(); }, d); };
  Cat.prototype.ambient = function(){ var self = this; this.later(function(){ if (!self.playing) self.ear(); self.ambient(); }, EAR_EVERY); };
  Cat.prototype.bigLoop = function(){ var self = this; this.later(function(){ if (!self.busyMode) { self.play(ORDER[self.k % ORDER.length]); self.k++; } self.bigLoop(); }, BIG_EVERY); };
  Cat.prototype.busyNext = function(){ var self = this; this.later(function(){ if (self.busyMode && !self.paused && !self.playing) { self.play(ORDER[self.k % ORDER.length]); self.k++; } }, 350); };
  Cat.prototype.start = function(){ this.clearAll(); this.paused = false; this.k = 0; this.play('wave'); this.ambient(); this.bigLoop(); };
  Cat.prototype.pause = function(){ if (this.paused) return; this.clearAll(); this.paused = true; };
  Cat.prototype.resume = function(){ if (!this.paused) return; this.paused = false; this.ambient(); this.bigLoop(); if (this.busyMode) this.busyNext(); else this.ear(); };
  Cat.prototype.toggle = function(){ if (this.paused) this.resume(); else this.pause(); };
  Cat.prototype.setBusy = function(b){ b = !!b; if (b === this.busyMode) return; this.busyMode = b; if (!this.paused && b && !this.playing) this.busyNext(); };
  Cat.prototype.destroy = function(){ if (this._ro) this._ro.disconnect(); this.clearAll(); this.el.removeEventListener('click', this._click); this.el.innerHTML = ''; all = all.filter(function(c){ return c !== this; }, this); };

  var api = {
    mount: function(el, opt){ var c = new Cat(el, opt); all.push(c); return c; },
    setBusy: function(b){ all.forEach(function(c){ c.setBusy(b); }); },
    setTheme: function(t){ all.forEach(function(c){ c.setTheme(t); }); },
    setColor: function(k){ all.forEach(function(c){ c.setColor(k); }); }
  };
  window.NoCatIcon = api;
})();
