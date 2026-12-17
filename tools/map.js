          /* Tabs, zoom and the readout for the map above (tools/map.js, inlined by
             tools/build_maps.py); the map's first view is complete without this. */
          (function () {
            var fig = document.currentScript.previousElementSibling;
            var map = fig.querySelector('.map'), tabs = fig.querySelector('.map-tabs');
            var zoomUi = fig.querySelector('.map-zoom'), hl = fig.querySelector('.pm-hl');
            var hint = fig.querySelector('.map-hint'), sr = fig.querySelector('.pm-sr');
            var when = fig.querySelector('.chart-when'), vals = fig.querySelector('.chart-vals');
            var LABELS = JSON.parse(map.getAttribute('data-labels'));
            var TAB_NAMES = Array.prototype.map.call(tabs.querySelectorAll('.map-tab'),
              function (b) { return b.textContent; });
            var touch = window.matchMedia && window.matchMedia('(hover: none)').matches;
            var idle = touch ? 'Tap a place' : 'Hover a place';
            when.textContent = idle;
            var cur = null, D = null, state = 'none';        /* data: none, loading, ready, failed */
            var home = map.getAttribute('data-vb').split(' ').map(Number), vb = home.slice();

            /* The place circles carry no index: a circle's position in the list is its row
               in the data, read here before any reordering. The districts' rows (name,
               legionnaires, any affiliation recorded, national core, socialists) are in the
               map itself, in the order of their outlines. */
            var places = Array.prototype.slice.call(map.querySelectorAll('.pm-places circle'));
            var circles = places;
            var cityLabels = map.querySelector('.pm-labels');
            var LABEL0 = +cityLabels.getAttribute('font-size');
            var shares = map.querySelector('.pm-shares');
            var dists = Array.prototype.slice.call(shares.querySelectorAll('path'));
            var DD = JSON.parse(map.getAttribute('data-districts'));
            dists.forEach(function (el, k) { el.setAttribute('data-k', k); });
            var R0 = +places[0].getAttribute('r');
            var X = places.map(function (c) { return +c.getAttribute('cx'); });
            var Y = places.map(function (c) { return +c.getAttribute('cy'); });

            /* a grid over the places, so the readout finds the nearest one to the pointer
               without anyone having to hit a 2-pixel dot */
            var CELL = 4, grid = {};
            X.forEach(function (x, i) {
              var k = Math.floor(x / CELL) + ',' + Math.floor(Y[i] / CELL);
              (grid[k] = grid[k] || []).push(i); });
            function nearest(px, py, maxD, only) {
              var best = null, bd = maxD * maxD, n = Math.ceil(maxD / CELL);
              var gx = Math.floor(px / CELL), gy = Math.floor(py / CELL);
              for (var a = gx - n; a <= gx + n; a++) for (var b = gy - n; b <= gy + n; b++) {
                var cell = grid[a + ',' + b]; if (!cell) continue;
                for (var j = 0; j < cell.length; j++) {
                  var i = cell[j]; if (only && !only[i]) continue;
                  var dx = X[i] - px, dy = Y[i] - py, d = dx * dx + dy * dy;
                  if (d < bd) { bd = d; best = i; }
                }
              }
              return best;
            }

            /* views: the places that carry the view's colour are drawn over the others */
            var COLOURED = [/(^| )l\d/, /(^| )(t\d|tu)/, /(^| )(s\d|su)/, /(^| )c( |$)/, null];
            var group = map.querySelector('.pm-places'), view = 0;
            function restack(v) {
              /* in the Legionnaires view the faded small places go under the others */
              var re = COLOURED[v], top = document.createDocumentFragment(),
                  under = document.createDocumentFragment();
              places.forEach(function (c) {
                var k = c.getAttribute('class') || '';
                (re && re.test(k) && !(v === 0 && /(^| )sm( |$)/.test(k)) ? top : under).appendChild(c); });
              group.appendChild(under); group.appendChild(top);
            }
            function setView(v) {
              view = +v;
              restack(view);
              map.setAttribute('class', 'map placemap v' + v);
              map.setAttribute('aria-label', LABELS[view]);
              tabs.querySelectorAll('.map-tab').forEach(function (b) {
                b.setAttribute('aria-pressed', b.getAttribute('data-v') === String(v)); });
              fig.querySelectorAll('.pm-sw').forEach(function (el) {
                el.classList.toggle('off', el.getAttribute('data-v').split(' ').indexOf(String(v)) < 0); });
              sr.textContent = 'Showing ' + TAB_NAMES[view];
              show(null);
            }
            tabs.hidden = false;
            tabs.addEventListener('click', function (e) {
              var b = e.target.closest('.map-tab'); if (b) setView(b.getAttribute('data-v')); });

            /* Zoom and pan. Drawing waits for the next frame, and the dots are resized only
               when the zoom changes, not on every step of a drag. They grow with the square
               root of the zoom, so a zoomed-in village separates from its neighbours. */
            var frame = 0, drawnW = home[2];
            function apply() {
              if (frame) return;
              frame = requestAnimationFrame(function () {
                frame = 0;
                map.setAttribute('viewBox', vb.join(' '));
                if (vb[2] !== drawnW) {
                  drawnW = vb[2];
                  var r = (R0 / Math.sqrt(home[2] / vb[2])).toFixed(2);
                  for (var i = 0; i < circles.length; i++) circles[i].setAttribute('r', r);
                  /* the city names keep their size on screen */
                  cityLabels.setAttribute('font-size', (LABEL0 * vb[2] / home[2]).toFixed(2));
                }
                if (cur !== null) mark(cur);
              });
            }
            function zoomAt(f, cx, cy) {
              var w = Math.min(home[2], Math.max(home[2] / 24, vb[2] / f));
              var h = w * home[3] / home[2], g = w / vb[2];
              vb = [cx - (cx - vb[0]) * g, cy - (cy - vb[1]) * g, w, h];
              clamp(); apply();
            }
            function clamp() {
              vb[0] = Math.min(Math.max(vb[0], home[0]), home[0] + home[2] - vb[2]);
              vb[1] = Math.min(Math.max(vb[1], home[1]), home[1] + home[3] - vb[3]);
            }
            var box = null;                          /* the map's screen box, kept for a gesture */
            function rect() { return box || map.getBoundingClientRect(); }
            function pt(x, y) {
              var b = rect();
              return [vb[0] + (x - b.left) / b.width * vb[2], vb[1] + (y - b.top) / b.height * vb[3]];
            }
            var hintTimer = 0;
            function say(t) {
              hint.textContent = t; hint.classList.add('on');
              clearTimeout(hintTimer);
              hintTimer = setTimeout(function () { hint.classList.remove('on'); }, 1400);
            }
            /* The wheel scrolls the page; with Ctrl or Cmd (and a trackpad pinch, which
               arrives as Ctrl + wheel) it zooms the map, in proportion to the wheel's travel. */
            map.addEventListener('wheel', function (e) {
              if (!(e.ctrlKey || e.metaKey)) { if (e.deltaY) say('Ctrl + scroll to zoom'); return; }
              if (!e.deltaY) return;
              e.preventDefault();
              var dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
              var p = pt(e.clientX, e.clientY);
              zoomAt(Math.exp(-Math.max(-200, Math.min(200, dy)) * 0.004), p[0], p[1]);
            }, {passive: false});

            /* Pointers. touch-action: pan-y (site.css) leaves a vertical swipe to the page,
               so the map never traps the scroll on a phone; a sideways drag pans, two
               fingers zoom, a tap picks the nearest place. */
            var ptrs = {}, drag = null, pinch = null;
            function startDrag(e) { drag = {x: e.clientX, y: e.clientY, vb: vb.slice(), moved: false}; }
            map.addEventListener('pointerdown', function (e) {
              if (e.pointerType === 'mouse' && e.button !== 0) return;
              ptrs[e.pointerId] = e; box = map.getBoundingClientRect();
              var ids = Object.keys(ptrs);
              if (ids.length === 1) startDrag(e);
              if (ids.length === 2) {
                var a = ptrs[ids[0]], b = ptrs[ids[1]];
                pinch = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); drag = null;
              }
            });
            map.addEventListener('pointermove', function (e) {
              if (!ptrs[e.pointerId]) {                       /* a plain hover */
                if (e.pointerType === 'mouse') hoverAt(e.clientX, e.clientY, false);
                return;
              }
              ptrs[e.pointerId] = e;
              var ids = Object.keys(ptrs);
              if (ids.length === 2 && pinch) {
                var a = ptrs[ids[0]], b = ptrs[ids[1]];
                var d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
                var m = pt((a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2);
                zoomAt(d / pinch, m[0], m[1]); pinch = d; return;
              }
              if (!drag) return;
              if (!drag.moved && Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4) {
                drag.moved = true; map.setPointerCapture(e.pointerId); map.classList.add('dragging');
              }
              if (!drag.moved) return;
              var bb = rect();
              vb = [drag.vb[0] - (e.clientX - drag.x) / bb.width * vb[2],
                    drag.vb[1] - (e.clientY - drag.y) / bb.height * vb[3], vb[2], vb[3]];
              clamp(); apply();
            });
            function up(e) {
              if (!ptrs[e.pointerId]) return;
              if (e.type === 'pointerup' && drag && !drag.moved && Object.keys(ptrs).length === 1)
                hoverAt(e.clientX, e.clientY, true);
              delete ptrs[e.pointerId];
              var ids = Object.keys(ptrs);
              if (ids.length < 2) pinch = null;
              if (ids.length === 1) startDrag(ptrs[ids[0]]);  /* after a pinch, keep panning */
              if (!ids.length) { drag = null; box = null; map.classList.remove('dragging'); }
            }
            map.addEventListener('pointerup', up);
            map.addEventListener('pointercancel', up);
            map.addEventListener('pointerleave', function (e) {
              if (e.pointerType === 'mouse' && !drag) show(null);
            });

            /* keyboard: arrows pan, + and - zoom, 0 resets */
            map.setAttribute('tabindex', '0');
            map.addEventListener('keydown', function (e) {
              var step = vb[2] / 8, k = e.key, c = [vb[0] + vb[2] / 2, vb[1] + vb[3] / 2];
              if (k === 'ArrowLeft') vb[0] -= step;
              else if (k === 'ArrowRight') vb[0] += step;
              else if (k === 'ArrowUp') vb[1] -= step;
              else if (k === 'ArrowDown') vb[1] += step;
              else if (k === '+' || k === '=') { e.preventDefault(); zoomAt(1.6, c[0], c[1]); return; }
              else if (k === '-' || k === '_') { e.preventDefault(); zoomAt(1 / 1.6, c[0], c[1]); return; }
              else if (k === '0') { e.preventDefault(); vb = home.slice(); apply(); return; }
              else return;
              e.preventDefault(); clamp(); apply();
            });
            zoomUi.hidden = false;
            fig.querySelector('.pm-howto').hidden = false;
            zoomUi.addEventListener('click', function (e) {
              var b = e.target.closest('button'); if (!b) return;
              var z = b.getAttribute('data-z');
              if (z === 'reset') { vb = home.slice(); apply(); return; }
              zoomAt(z === 'in' ? 1.6 : 1 / 1.6, vb[0] + vb[2] / 2, vb[1] + vb[3] / 2);
            });

            /* The readout: the nearest place within a few pixels of the pointer or the tap;
               in the national-core view, the district under it. The place data are fetched on
               first use, so the page itself carries only the dots. */
            function hoverAt(x, y, tap) {
              if (view === 4) {
                var el = document.elementFromPoint(x, y);
                var k = el && el.parentNode === shares ? +el.getAttribute('data-k') : null;
                show(k === null ? null : 'k' + k);
                return;
              }
              var b = rect(), p = pt(x, y), reach = (tap ? 14 : 8) * vb[2] / b.width;
              show(nearest(p[0], p[1], reach, null));
            }
            var onDist = null;
            function showDistrict(k) {
              var el = dists[k], r = DD[k], bits = [];
              if (onDist) onDist.classList.remove('on');
              onDist = el; el.classList.add('on'); shares.appendChild(el);   /* its outline on top */
              hl.classList.add('off');
              when.textContent = 'District ' + r[0];
              bits.push('Legionnaires&nbsp;<b>' + num(r[1]) + '</b>');
              bits.push('any affiliation recorded&nbsp;<b>' + num(r[2]) + '</b>'
                        + (r[1] ? ' (' + Math.round(r[2] / r[1] * 100) + '%)' : ''));
              bits.push('National core&nbsp;<b>' + num(r[3]) + '</b>'
                        + (r[1] ? ' (' + (r[3] / r[1] * 100).toFixed(1) + '% of legionnaires)' : ''));
              bits.push('Socialists&nbsp;<b>' + num(r[4]) + '</b>');
              vals.innerHTML = bits.join(' &middot; ');
            }
            function num(v) { return v.toLocaleString('en-GB'); }
            function mark(i) {
              if (typeof i !== 'number') return;
              var c = places[i], r = +c.getAttribute('r');
              hl.setAttribute('cx', c.getAttribute('cx')); hl.setAttribute('cy', c.getAttribute('cy'));
              hl.setAttribute('r', (r * 1.9).toFixed(2));
              hl.classList.remove('off');
            }
            function show(i) {
              if (i === cur) return;
              cur = i;
              if (onDist && (i === null || typeof i === 'number')) { onDist.classList.remove('on'); onDist = null; }
              if (i === null) { hl.classList.add('off'); when.textContent = idle; vals.innerHTML = ''; return; }
              if (typeof i === 'string') { showDistrict(+i.slice(1)); return; }
              mark(i);
              if (state === 'failed') { when.textContent = 'Place data unavailable'; vals.innerHTML = ''; return; }
              if (state !== 'ready') { when.textContent = 'Loading…'; load(); return; }
              var r = D[i], bits = [];
              when.textContent = r[0] + (r[1] && r[1].toLowerCase() !== r[0].toLowerCase() ? ', district ' + r[1] : '');
              if (r[2] !== null) bits.push(num(r[2]) + ' inhabitants' + (r[3] !== null ? ', ' + r[3] + '% Czech' : ''));
              bits.push('Theatre&nbsp;<b>' + (r[4] === null ? 'no' : r[4] ? 'from ' + r[4] : 'yes') + '</b>');
              bits.push('Sokol&nbsp;<b>' + (r[5] === null ? 'no' : r[5] ? 'from ' + r[5] : 'yes') + '</b>');
              bits.push('Czech cooperative&nbsp;<b>' + (r[6] ? 'yes' : 'no') + '</b>');
              bits.push('Legionnaires&nbsp;<b>' + num(r[7]) + '</b>'
                        + (r[2] ? ' (' + (r[7] / r[2] * 1000).toFixed(1) + ' per 1,000)' : ''));
              vals.innerHTML = bits.join(' &middot; ');
            }
            function load() {
              if (state !== 'none') return;
              state = 'loading';
              /* the address carries a hash of the data, so a cached page never meets newer
                 data; the length check catches a mismatch anyway. One try only. */
              var ctl = window.AbortController ? new AbortController() : null;
              if (ctl) setTimeout(function () { ctl.abort(); }, 8000);   /* a stalled request fails */
              fetch(map.getAttribute('data-src'), ctl ? {signal: ctl.signal} : {}).then(function (x) {
                if (!x.ok) throw new Error(x.status);
                return x.json();
              }).then(function (d) {
                if (!Array.isArray(d) || d.length !== +map.getAttribute('data-n')) throw new Error('size');
                D = d; state = 'ready';
              }).catch(function () {
                state = 'failed';
              }).then(function () { var i = cur; cur = undefined; show(i); });
            }
          })();
