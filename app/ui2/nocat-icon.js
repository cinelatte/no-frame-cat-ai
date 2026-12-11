/*!
 * NoCat 움직이는 아이콘 — NO FRAME CAT 위쪽 막대용 (빨간 선 · 흰 선을 한 파일로 합침)
 * 쓰는 법:
 *   var cat = NoCatIcon.mount(document.getElementById('appIcon'), { theme: 'dark', color: 'red' });   // color: 'red' | 'white'
 *   cat.setColor('white') / NoCatIcon.setColor('red')  // 선 색 바꾸기
 *   cat.setBusy(true);   // 작업 중(불러오기·저장 등): 동작을 쉬지 않고 차례로 재생
 *   cat.setBusy(false);  // 평소: 가끔 귀 쫑긋·깜빡, 약 1분마다 큰 동작
 *   cat.setTheme('light');  // 밝은 테마 ('dark' | 'light')
 *   NoCatIcon.setBusy(true) / NoCatIcon.setTheme('dark')  // 화면의 모든 노캣 아이콘에 한 번에 적용
 * 아이콘을 클릭하면 멈추고, 다시 클릭하면 이어서 움직입니다 (cat.pause() / cat.resume() / cat.toggle()).
 * 마스크·앞발 안쪽 색은 테마에 맞춰 바뀌며, 막대 색이 다르면 컨테이너에 CSS 변수 --nc-bg 로 지정하면 됩니다.
 */
(function(){
  'use strict';
  var LINES = { red: { dark: '#EE2B3F', light: '#EE2B3F' },      /* 받은 빨간 선 파일 그대로 */
                white: { dark: '#e9e9ec', light: '#5a5d66' } };   /* 받은 흰 선 파일 그대로 */
  var FILL = { dark: '#1b1c20', light: '#ffffff' };
  var BIG_EVERY = 60000, ORDER = ['wash', 'mask', 'knead', 'tilt', 'frown', 'wave'];
  var REST_L = 'translate(124px,190px)', REST_R = 'translate(176px,190px)';
  var all = [];

  function svgMarkup(){
    var F = 'style="fill:var(--nc-fill)"';
    var paw = function(c, rest){ return '<g class="' + c + '" style="transform:' + rest + '"><path class="aO" d="M-3 0 L3 0" stroke-width="27.6"/><path class="aI" d="M-3 0 L3 0" style="stroke:var(--nc-fill)" stroke-width="20"/></g>'; };
    return '<svg viewBox="56 28 188 188" width="100%" height="100%" role="img" aria-label="NO FRAME CAT" style="display:block;overflow:visible">' +
      '<g fill="none" style="stroke:var(--nc-line)" stroke-linecap="round" stroke-linejoin="round" stroke-width="3.8">' +
      '<g class="face" style="transform-origin:150px 188px">' +
        '<path class="earL" style="transform-origin:96px 84px" d="M86 96 L80 44 L130 62"/>' +
        '<path class="earR" style="transform-origin:204px 84px" d="M214 96 L220 44 L170 62"/>' +
        '<path d="M76 124 C72 78 108 54 150 54 C192 54 228 78 224 124 C222 168 190 188 150 188 C110 188 78 168 76 124 Z"/>' +
        '<g transform="translate(116 70) rotate(-28)"><rect x="-17" y="-7" width="34" height="14" rx="7"/><path d="M-5 -7 V7 M5 -7 V7" stroke-width="2.4"/></g>' +
        '<g class="eyes" style="transform-origin:150px 112px"><circle cx="122" cy="112" r="6" style="fill:var(--nc-line)" stroke="none"/><circle cx="178" cy="112" r="6" style="fill:var(--nc-line)" stroke="none"/></g>' +
        '<g class="eyesC" style="opacity:0"><path d="M113 112 H131 M169 112 H187"/></g>' +
        '<path class="brL" style="transform-origin:132px 102px" d="M108 97 L132 102" stroke-width="3.2"/>' +
        '<path class="brR" style="transform-origin:168px 102px" d="M192 97 L168 102" stroke-width="3.2"/>' +
        '<g class="mask">' +
          '<path d="M100 126 H200 V172 H100 Z" ' + F + '/>' +
          '<path d="M100 140 H200 M100 158 H200" stroke-width="2" opacity=".5"/>' +
          '<path d="M118 164 V134 L136 164 V134"/><ellipse cx="166" cy="149" rx="12" ry="15"/>' +
          '<path d="M100 130 L74 122 M200 130 L226 122" stroke-width="3"/>' +
        '</g>' +
        paw('pawL', REST_L) + paw('pawR', REST_R) +
      '</g></g></svg>';
  }
  var T = function(x, y, extra){ return 'translate(' + x + 'px,' + y + 'px)' + (extra || ''); };

  function Cat(el, opt){
    opt = opt || {};
    this.el = el; el.innerHTML = svgMarkup(); el.style.cursor = 'pointer';
    var q = function(s){ return el.querySelector(s); };
    this.p = { face: q('.face'), earL: q('.earL'), earR: q('.earR'), eyes: q('.eyes'), eyesC: q('.eyesC'), brL: q('.brL'), brR: q('.brR'), mask: q('.mask'),
               pawL: q('.pawL'), pawR: q('.pawR'), aOR: q('.pawR .aO'), aIR: q('.pawR .aI') };
    this.anims = []; this.timers = []; this.paused = false; this.busyMode = false; this.k = 0; this.playing = false;
    var self = this; this._click = function(){ self.toggle(); }; el.addEventListener('click', this._click);
    this.color = LINES[opt.color] ? opt.color : 'red';
    this.setTheme(opt.theme || 'dark');
    this.fitLines(); this._ro = window.ResizeObserver ? new ResizeObserver(function(){ self.fitLines(); }) : null; if (this._ro) this._ro.observe(el);
    this.busyMode = !!opt.busy;
    this.start();
  }
  /* keep lines at least ~1.25 screen pixels when the icon is drawn small (e.g. 40px on a 100% display);
     at larger sizes / high-DPI screens the lines stay exactly as thin as the homepage drawing */
  Cat.prototype.fitLines = function(){
    var w = this.el.getBoundingClientRect().width || 40, dpr = window.devicePixelRatio || 1;
    var k = Math.max(1, Math.min(1.8, 1.25 / (3.8 * w * dpr / 188)));
    if (this._k === k) return; this._k = k;
    [].forEach.call(this.el.querySelectorAll('[stroke-width]'), function(n){
      if (!n.hasAttribute('data-sw')) n.setAttribute('data-sw', n.getAttribute('stroke-width'));
      var b = parseFloat(n.getAttribute('data-sw'));
      if (n.classList.contains('aI')) n.setAttribute('stroke-width', (27.6 - 7.6 * k).toFixed(2));
      else if (n.classList.contains('aO')) n.setAttribute('stroke-width', b);
      else n.setAttribute('stroke-width', (b * k).toFixed(2));
    });
  };
  Cat.prototype.setTheme = function(t){
    this.theme = t === 'light' ? 'light' : 'dark';
    this.el.style.setProperty('--nc-line', LINES[this.color][this.theme]);
    this.el.style.setProperty('--nc-fill', 'var(--nc-bg, ' + FILL[this.theme] + ')');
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

  /* ---- small motion: ear twitch + blink ---- */
  Cat.prototype.amb = function(){
    var ear = Math.random() < .5 ? 'earL' : 'earR', s = ear === 'earL' ? -1 : 1;
    this.an(ear, [{ transform: 'rotate(0)' }, { transform: 'rotate(' + (14 * s) + 'deg)', offset: .2 }, { transform: 'rotate(0)', offset: .45 }, { transform: 'rotate(' + (9 * s) + 'deg)', offset: .65 }, { transform: 'rotate(0)' }], { duration: 520, easing: 'ease-in-out' });
    this.blink(700); return 900;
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
  /* ---- cat wash: paws up to the eyes, eyes shut "- -" ---- */
  Cat.prototype.wash = function(){
    var L = [{ transform: REST_L }, { transform: T(100, 172), offset: .06 }, { transform: T(100, 146), offset: .1 }, { transform: T(110, 126), offset: .15, easing: 'ease-out' }];
    var R = [{ transform: REST_R }, { transform: T(200, 172), offset: .06 }, { transform: T(200, 146), offset: .1 }, { transform: T(190, 126), offset: .15, easing: 'ease-out' }];
    for (var i = 0; i < 4; i++) { var o = .15 + i * .16; L.push({ transform: T(116, 117, ' rotate(-12deg)'), offset: o + .08 }, { transform: T(110, 126), offset: o + .16 }); R.push({ transform: T(184, 117, ' rotate(12deg)'), offset: o + .12 }, { transform: T(190, 126), offset: o + .16 }); }
    L.push({ transform: T(100, 146), offset: .87 }, { transform: T(100, 172), offset: .93 }, { transform: REST_L });
    R.push({ transform: T(200, 146), offset: .87 }, { transform: T(200, 172), offset: .93 }, { transform: REST_R });
    this.an('pawL', L, { duration: 3000, easing: 'ease-in-out' }); this.an('pawR', R, { duration: 3000, easing: 'ease-in-out' });
    var shut = [{ opacity: 1 }, { opacity: 1, offset: .12 }, { opacity: 0, offset: .15 }, { opacity: 0, offset: .82 }, { opacity: 1, offset: .85 }, { opacity: 1 }];
    this.an('eyes', shut, { duration: 3000 });
    this.an('eyesC', shut.map(function(f){ return { opacity: 1 - f.opacity, offset: f.offset }; }), { duration: 3000 });
    this.an('face', [{ transform: 'rotate(0)' }, { transform: 'rotate(3deg)', offset: .3 }, { transform: 'rotate(-3deg)', offset: .55 }, { transform: 'rotate(2deg)', offset: .75 }, { transform: 'rotate(0)' }], { duration: 3000, easing: 'ease-in-out' });
    return 3100;
  };
  /* ---- fix the mask: paws grab both sides and push it up ---- */
  Cat.prototype.mask = function(){
    var o = function(x){ var L = x === 'L', a = L ? 104 : 196, b = L ? 98 : 202, rest = L ? REST_L : REST_R;
      return [{ transform: rest }, { transform: T(a, 176), offset: .1 }, { transform: T(b, 158), offset: .2, easing: 'ease-out' }, { transform: T(b, 158), offset: .32 }, { transform: T(b, 150), offset: .45, easing: 'cubic-bezier(.3,1.6,.5,1)' }, { transform: T(b, 150), offset: .62 }, { transform: T(b, 152), offset: .68 }, { transform: T(a, 176), offset: .84 }, { transform: rest }]; };
    this.an('pawL', o('L'), { duration: 2400 }); this.an('pawR', o('R'), { duration: 2400 });
    this.an('mask', [{ transform: 'translateY(0)' }, { transform: 'translateY(0)', offset: .32 }, { transform: 'translateY(-8px)', offset: .45, easing: 'cubic-bezier(.3,1.6,.5,1)' }, { transform: 'translateY(-8px)', offset: .62 }, { transform: 'translateY(-6px)', offset: .68 }, { transform: 'translateY(-6px)', offset: .8 }, { transform: 'translateY(0)' }], { duration: 2400 });
    this.blink(1150); return 2500;
  };
  /* ---- knead: paws press in turn at the chin ---- */
  Cat.prototype.knead = function(){
    var L = [{ transform: REST_L }, { transform: T(124, 190), offset: .15 }], R = [{ transform: REST_R }, { transform: T(176, 190), offset: .15 }], F = [{ transform: 'translateY(0) rotate(0)' }];
    for (var i = 0; i < 4; i++) { var o = .15 + i * .16;
      L.push({ transform: T(124, 196, ' scale(1.12,.82)'), offset: o + .05 }, { transform: T(124, 190), offset: o + .1 });
      R.push({ transform: T(176, 196, ' scale(1.12,.82)'), offset: o + .13 }, { transform: T(176, 190), offset: o + .16 });
      F.push({ transform: 'translateY(2px) rotate(-2deg)', offset: o + .05 }, { transform: 'translateY(2px) rotate(2deg)', offset: o + .13 }); }
    L.push({ transform: REST_L }); R.push({ transform: REST_R }); F.push({ transform: 'translateY(0) rotate(0)' });
    this.an('pawL', L, { duration: 3000, easing: 'ease-in-out' }); this.an('pawR', R, { duration: 3000, easing: 'ease-in-out' });
    this.an('face', F, { duration: 3000, easing: 'ease-in-out' });
    this.blink(1600); return 3100;
  };
  /* ---- head tilt ---- */
  Cat.prototype.tilt = function(){
    this.an('face', [{ transform: 'rotate(0) translateY(0) scale(1,1)' }, { transform: 'rotate(-10deg)', offset: .22, easing: 'ease-in-out' }, { transform: 'rotate(9deg)', offset: .52, easing: 'ease-in-out' },
      { transform: 'rotate(0) translateY(-8px) scale(1,1)', offset: .7, easing: 'ease-in' }, { transform: 'rotate(0) translateY(0) scale(1.07,.9)', offset: .8, easing: 'ease-out' },
      { transform: 'rotate(0) translateY(0) scale(.97,1.03)', offset: .9 }, { transform: 'rotate(0) translateY(0) scale(1,1)' }], { duration: 1900 });
    this.blink(1500); return 2000;
  };
  /* ---- frown, then pop ---- */
  Cat.prototype.frown = function(){
    var b = function(d){ return [{ transform: 'rotate(0)' }, { transform: 'rotate(' + d + 'deg) translateY(-1px)', offset: .15 }, { transform: 'rotate(' + d + 'deg) translateY(-1px)', offset: .55 }, { transform: 'rotate(0)', offset: .7 }, { transform: 'rotate(0)' }]; };
    this.an('brL', b(20), { duration: 1800, easing: 'ease-out' }); this.an('brR', b(-20), { duration: 1800, easing: 'ease-out' });
    this.an('face', [{ transform: 'scale(1,1)' }, { transform: 'scale(.93,.88)', offset: .15, easing: 'ease-in-out' }, { transform: 'scale(.95,.87)', offset: .35 }, { transform: 'scale(.93,.88)', offset: .55, easing: 'cubic-bezier(.2,1.6,.4,1)' }, { transform: 'scale(1.08,1.06)', offset: .66, easing: 'ease-in-out' }, { transform: 'scale(.98,1.01)', offset: .78 }, { transform: 'scale(1,1)' }], { duration: 1800 });
    this.an('earL', [{ transform: 'rotate(0)' }, { transform: 'rotate(-12deg)', offset: .25 }, { transform: 'rotate(10deg)', offset: .5 }, { transform: 'rotate(-6deg)', offset: .75 }, { transform: 'rotate(0)' }], { duration: 560, delay: 1180 });
    this.an('earR', [{ transform: 'rotate(0)' }, { transform: 'rotate(12deg)', offset: .25 }, { transform: 'rotate(-10deg)', offset: .5 }, { transform: 'rotate(6deg)', offset: .75 }, { transform: 'rotate(0)' }], { duration: 560, delay: 1180 });
    return 2100;
  };

  /* ---- scheduling ---- */
  Cat.prototype.play = function(k){ var self = this; this.anims.forEach(function(a){ a.cancel(); }); this.anims = []; this.playing = true; var d = this[k](); this.later(function(){ self.playing = false; if (self.busyMode && !self.paused) self.busyNext(); }, d); };
  Cat.prototype.ambient = function(){ var self = this; this.later(function(){ if (!self.playing && !self.busyMode) self.amb(); self.ambient(); }, 8000 + Math.random() * 6000); };
  Cat.prototype.bigLoop = function(){ var self = this; this.later(function(){ if (!self.busyMode) { self.play(ORDER[self.k % ORDER.length]); self.k++; } self.bigLoop(); }, BIG_EVERY); };
  Cat.prototype.busyNext = function(){ var self = this; this.later(function(){ if (self.busyMode && !self.paused && !self.playing) { self.play(ORDER[self.k % ORDER.length]); self.k++; } }, 350); };
  Cat.prototype.start = function(){ this.clearAll(); this.paused = false; this.k = 0; this.play('wave'); this.ambient(); this.bigLoop(); };
  Cat.prototype.pause = function(){ if (this.paused) return; this.clearAll(); this.paused = true; };
  Cat.prototype.resume = function(){ if (!this.paused) return; this.paused = false; this.ambient(); this.bigLoop(); if (this.busyMode) this.busyNext(); else this.amb(); };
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
