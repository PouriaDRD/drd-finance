"""Real-engine regression of mobile row geometry and guest deep-link login."""

import os
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import sync_playwright

from apps.accounts.models import UserModel

EMAIL = "navigation-103@example.invalid"
PASSWORD = "Synthetic-nav-hotfix-831!"
# The exact old layout declarations responsible for the mixed-version failure.
LEGACY_MOBILE = """
@media (max-width:760px) {
  .compact-header.public-header[data-site-header] {
    height:auto; min-height:0;
    grid-template-columns:minmax(0,1fr) minmax(0,1fr);
    grid-template-rows:minmax(42px,auto) minmax(36px,auto);
    padding:.25rem .75rem .35rem; gap:.15rem;
  }
  .public-header .header-start {grid-row:1;grid-column:1;height:auto;}
  .public-header .header-actions {grid-row:1;grid-column:2;height:auto;}
  .public-nav {grid-column:1 / -1;grid-row:2;gap:.65rem;flex-wrap:nowrap;}
}
"""

GEOMETRY = """h => {
  const r=e=>e.getBoundingClientRect(), box=r(h),
        theme=r(h.querySelector('[data-theme-toggle]')),
        brand=r(h.querySelector('.header-brand')),
        word=h.querySelector('.header-brand-text'), nav=h.querySelector('.public-nav'),
        links=nav?[...nav.querySelectorAll('a')].map(r):[],
        centerY=o=>o.top+o.height/2, centerX=o=>o.left+o.width/2,
        center=links.length?(Math.min(...links.map(a=>a.left))+Math.max(...links.map(a=>a.right)))/2:null,
        left=links.length?Math.min(...links.map(a=>a.left)):null,
        right=links.length?Math.max(...links.map(a=>a.right)):null,
        layer=getComputedStyle(h,'::before'), bottom=document.querySelector('[data-mobile-nav]'),
        items=bottom?[...bottom.children].map(r).filter(x=>x.width>0&&x.height>0):[];
  return {width:box.width,height:box.height, center:center===null?0:Math.abs(center-centerX(box)),
    rowError:Math.max(...[theme,brand,...links].map(a=>Math.abs(centerY(a)-centerY(box)))),
    inside:[theme,brand,...links].every(a=>a.top>=box.top-1&&a.bottom<=box.bottom+1&&a.left>=box.left-1&&a.right<=box.right+1),
    sides:brand.right<=theme.left && (!nav || (brand.right<=left+1 && theme.left>=right-1)),
    brandVisible:getComputedStyle(word).display!=='none',
    edgeDelta:Math.abs((brand.left-box.left)-(box.right-theme.right)),
    glass:layer.backdropFilter||layer.webkitBackdropFilter,
    bottomCount:items.length,bottomSpread:items.length?Math.max(...items.map(a=>a.width))-Math.min(...items.map(a=>a.width)):0,
    top:box.top};
}"""


class NavigationFlowBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        UserModel.objects.create_user(EMAIL, PASSWORD)

    @contextmanager
    def browser(self, *, mobile):
        engine = os.environ.get("DRD_NAV_ENGINE", "chromium")
        with sync_playwright() as pw:
            launch = {"headless": True}
            if engine == "chromium" and os.environ.get("DRD_QA_BROWSER"):
                launch["executable_path"] = os.environ["DRD_QA_BROWSER"]
            with getattr(pw, engine).launch(**launch) as browser:
                options = {"viewport": {"width": 390 if mobile else 1440, "height": 844}}
                if mobile and engine != "firefox":
                    options.update(is_mobile=True, has_touch=True, device_scale_factor=2)
                with browser.new_context(**options) as context:
                    page = context.new_page()
                    page.set_default_timeout(15000)
                    yield page, engine

    def go(self, page, target):
        response = page.goto(self.live_server_url + target, wait_until="load")
        self.assertIsNotNone(response)
        self.assertEqual(response.status, 200)

    def sign_in(self, page, target):
        self.go(page, target)
        self.assertEqual(urlsplit(page.url).path, reverse("login"))
        self.assertEqual(parse_qs(urlsplit(page.url).query)["next"], [target])
        form = page.locator("form.auth-form")
        self.assertEqual(form.get_attribute("action"), reverse("login"))
        self.assertEqual(form.locator('input[name="next"]').input_value(), target)
        form.locator('input[name="username"]').fill(EMAIL)
        form.locator('input[name="password"]').fill(PASSWORD)
        with page.expect_navigation(wait_until="load") as navigation:
            form.locator('button[type="submit"]').click()
        self.assertEqual(navigation.value.status, 200)
        self.assertEqual(page.url, self.live_server_url + target)

    def check_geometry(self, page, *, width, panel):
        page.set_viewport_size({"width": width, "height": 844})
        page.evaluate("document.fonts.ready")
        header = page.locator("[data-site-header]")
        for theme in ("light", "dark"):
            page.locator("html").evaluate("(e,t)=>e.dataset.theme=t", theme)
            result = header.evaluate(GEOMETRY)
            self.assertLessEqual(result["center"], 1.5, (width, panel, result))
            self.assertLessEqual(result["rowError"], 1.5, (width, panel, result))
            self.assertTrue(result["inside"] and result["sides"], (width, panel, result))
            self.assertEqual(result["brandVisible"], width > 760, (width, panel, result))
            self.assertAlmostEqual(result["height"], 54 if width <= 760 else 56, delta=1)
            if width <= 760:
                self.assertLessEqual(result["edgeDelta"], 5, (width, panel, result))
                if panel:
                    self.assertEqual(result["bottomCount"], 5)
                    self.assertLessEqual(result["bottomSpread"], 1.5)
            if page.evaluate(
                "CSS.supports('backdrop-filter','blur(1px)')||CSS.supports('-webkit-backdrop-filter','blur(1px)')"
            ):
                self.assertEqual(result["glass"], "blur(24px)")

    def test_mobile_geometry_including_cached_legacy_css(self):
        for mobile in (True, False):
            with self.browser(mobile=mobile) as (page, engine):
                widths = (280, 320, 360, 390, 430, 760) if mobile else (761, 1024, 1440)
                for route in ("home", "guide", "downloads", "login"):
                    self.go(page, reverse(route))
                    for width in widths:
                        self.check_geometry(page, width=width, panel=False)
                    if mobile:
                        page.evaluate(
                            """css => {const old=document.createElement('style');old.textContent=css;document.querySelector('link[href*="/css/navigation.css"]').before(old);} """,
                            LEGACY_MOBILE,
                        )
                        for width in widths:
                            self.check_geometry(page, width=width, panel=False)
                self.sign_in(page, reverse("dashboard"))
                for width in widths:
                    self.check_geometry(page, width=width, panel=True)
                print(
                    f"[PASS] {engine} mobile={mobile}: explicit row, side placement, real center, themes and glass CSS"
                )

    def test_guest_deep_link_with_service_worker(self):
        with self.browser(mobile=True) as (page, engine):
            self.go(page, reverse("home"))
            # Chromium must exercise the actual active worker; other engines
            # also exercise navigation but headless SW support may differ.
            if engine == "chromium":
                page.wait_for_function(
                    "navigator.serviceWorker && navigator.serviceWorker.controller !== null",
                    timeout=20000,
                )
                print("[PASS] real Chromium service worker controls the page")
            target = reverse("reports") + "?year=1405&month=9"
            self.sign_in(page, target)
            self.go(page, reverse("profile"))
            self.check_geometry(page, width=390, panel=True)
            print(
                f"[PASS] {engine}: guest private URL -> login POST -> exact authenticated URL, HTTP 200"
            )
