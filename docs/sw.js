/* Warhammer Pile of Potential — Offline Service Worker.
   Generated automatically by pop/pwa.py; do not hand-edit. */
(function () {
  "use strict";

  var CACHE_PREFIX = "warhammer-pop-";
  var CACHE_NAME = "warhammer-pop-90dbe07f4004";
  var PRECACHE = [
  "./40k.html",
  "./aos.html",
  "./assets/app.js",
  "./assets/hero_40k.jpg",
  "./assets/hero_aos.jpg",
  "./assets/hero_home.jpg",
  "./assets/hero_killteam.jpg",
  "./assets/hero_warcry.jpg",
  "./assets/hobby.css",
  "./assets/hobby.js",
  "./assets/icon.svg",
  "./assets/style.css",
  "./index.html",
  "./kill-team.html",
  "./manifest.webmanifest",
  "./plan-magmic-fyrd.html",
  "./plan-magmic-fyrd.ics",
  "./tools.html",
  "./warcry.html"
];

  self.addEventListener("install", function (event) {
    event.waitUntil(
      caches.open(CACHE_NAME).then(function (cache) {
        return cache.addAll(PRECACHE);
      }).then(function () {
        return self.skipWaiting();
      })
    );
  });

  self.addEventListener("activate", function (event) {
    event.waitUntil(
      caches.keys().then(function (keys) {
        return Promise.all(
          keys.filter(function (key) {
            return key.indexOf(CACHE_PREFIX) === 0 && key !== CACHE_NAME;
          }).map(function (key) {
            return caches.delete(key);
          })
        );
      }).then(function () {
        return self.clients.claim();
      })
    );
  });

  self.addEventListener("fetch", function (event) {
    var req = event.request;
    if (!req || req.method !== "GET") return;
    var url;
    try {
      url = new URL(req.url);
    } catch (e) {
      return;
    }
    if (url.origin !== self.location.origin) return;

    var accept = req.headers ? (req.headers.get("accept") || "") : "";
    var isNav = req.mode === "navigate" || accept.indexOf("text/html") !== -1;

    event.respondWith(
      caches.open(CACHE_NAME).then(function (cache) {
        return cache.match(req, { ignoreSearch: true }).then(function (cached) {
          var networkFetch = fetch(req).then(function (response) {
            if (response && response.ok && response.type === "basic") {
              return cache.put(req, response.clone()).then(function () {
                return response;
              });
            }
            return response;
          }).catch(function () {
            if (cached) return cached;
            if (isNav) {
              return cache.match("./index.html").then(function (fallback) {
                return fallback || new Response("Offline", {
                  status: 503,
                  statusText: "Service Unavailable",
                  headers: { "Content-Type": "text/plain; charset=utf-8" }
                });
              });
            }
            return new Response("", { status: 504, statusText: "Offline" });
          });

          if (cached) {
            if (event.waitUntil) event.waitUntil(networkFetch);
            return cached;
          }
          return networkFetch;
        });
      })
    );
  });
})();
