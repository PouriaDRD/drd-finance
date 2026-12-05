"""Real browser navigation regression: live Django markup, not UA spoofing."""

import base64
import os
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import sync_playwright
from apps.accounts.models import UserModel


class NavigationBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        UserModel.objects.create_user("nav-fixture@example.invalid", "Synthetic-nav-932!")

    def test_public_and_panel_glass_geometry(self):
        engine = os.environ.get("DRD_NAV_ENGINE", "chromium")
        with sync_playwright() as pw:
            browser_type = getattr(pw, engine)
            launch = {"headless": True}
            if engine == "chromium" and os.environ.get("DRD_QA_BROWSER"):
                launch["executable_path"] = os.environ["DRD_QA_BROWSER"]
            with browser_type.launch(**launch) as browser:
                visual = self.calibrate_capture(browser, engine)
                page = browser.new_page(
                    viewport={"width": 1440, "height": 844}, device_scale_factor=1
                )
                page.set_default_timeout(15000)
                for route in (
                    "home",
                    "guide",
                    "downloads",
                    "login",
                    "register",
                    "dashboard",
                    "profile",
                ):
                    if route == "dashboard":
                        page.goto(self.live_server_url + reverse("login"))
                        page.locator('input[name="username"]').fill("nav-fixture@example.invalid")
                        page.locator('input[name="password"]').fill("Synthetic-nav-932!")
                        page.locator('form.auth-form button[type="submit"]').click()
                        page.wait_for_url("**/panel/dashboard/")
                    response = page.goto(self.live_server_url + reverse(route))
                    self.assertEqual(response.status, 200)
                    header = page.locator("[data-site-header]")
                    for width in (320, 390, 760, 761, 1024, 1440):
                        page.set_viewport_size({"width": width, "height": 844})
                        page.evaluate("document.fonts.ready")
                        for theme in ("light", "dark"):
                            page.locator("html").evaluate("(e,t)=>e.dataset.theme=t", theme)
                            result = header.evaluate("""h => {
                              const r=e=>e.getBoundingClientRect(), box=r(h), a=r(h.querySelector('.header-start')), b=r(h.querySelector('.header-actions'));
                              const nav=h.querySelector('.public-nav'), n=nav&&r(nav);
                              const glass=getComputedStyle(h,'::before');
                              const bottom=document.querySelector('[data-mobile-nav]');
                              const items=bottom&&[...bottom.children].filter(e=>e.getBoundingClientRect().width>0).map(e=>r(e).width);
                              return {overflow:document.documentElement.scrollWidth>innerWidth+2,
                                center:n?Math.abs(n.left+n.right-box.left-box.right)/2:0,
                                overlap:n&&(n.right>a.left+1||n.left<b.right-1),
                                brand:getComputedStyle(h.querySelector('.header-brand-text')).display,
                                blur:glass.backdropFilter||glass.webkitBackdropFilter,
                                alpha:glass.backgroundColor,
                                bottom:items&&items.length?Math.max(...items)-Math.min(...items):0};
                            }""")
                            self.assertFalse(result["overflow"], (route, width, theme, result))
                            self.assertLessEqual(result["center"], 1.5, (route, width, result))
                            self.assertFalse(result["overlap"], (route, width, result))
                            self.assertEqual(result["brand"] == "none", width <= 760)
                            self.assertLessEqual(result["bottom"] or 0, 1.5)
                            # Unsupported engines intentionally use the opaque fallback.
                            supports = page.evaluate(
                                "CSS.supports('backdrop-filter','blur(1px)')||CSS.supports('-webkit-backdrop-filter','blur(1px)')"
                            )
                            if supports:
                                self.assertEqual(result["blur"], "blur(24px)")
                    if route in ("home", "dashboard"):
                        self.assert_glass_pixels(page, header, visual, bottom=False)
                        if route == "dashboard":
                            self.assert_glass_pixels(
                                page, page.locator("[data-mobile-nav]"), visual, bottom=True
                            )
                    if route == "home" and engine == "chromium":
                        page.emulate_media(forced_colors="active")
                        self.assertEqual(
                            header.evaluate("h=>getComputedStyle(h, '::before').backdropFilter"),
                            "none",
                        )
                        page.emulate_media(forced_colors="none")
                print(
                    f"[PASS] {engine}: live routes, geometry, two themes, glass CSS and pixel safety"
                )
                print(f"NAV_VISUAL={visual}")

    def deviation(self, page, element):
        # Viewport screenshot avoids element-only clipping/scrolling differences.
        box = element.bounding_box()
        self.assertIsNotNone(box)
        x = int(box["x"] + box["width"] * 0.28)
        y = int(box["y"] + 15)
        png = base64.b64encode(page.screenshot()).decode("ascii")
        return page.evaluate(
            """async ({data,x,y}) => {
          const image=new Image(); image.src='data:image/png;base64,'+data;
          await image.decode(); const c=document.createElement('canvas');
          c.width=image.width;c.height=image.height;const ctx=c.getContext('2d');ctx.drawImage(image,0,0);
          const a=ctx.getImageData(x,y,80,1).data;
          const v=[];for(let i=0;i<a.length;i+=4)v.push((a[i]+a[i+1]+a[i+2])/3);
          const mean=v.reduce((s,n)=>s+n,0)/v.length;
          return Math.sqrt(v.reduce((s,n)=>s+(n-mean)**2,0)/v.length);
        }""",
            {"data": png, "x": x, "y": y},
        )

    def calibrate_capture(self, browser, engine):
        # Independent reference, no Finance templates or CSS. Firefox drawSnapshot
        # can omit backdrop-filter even when WebRender displays it (Mozilla 2024121,
        # 1657997). Only a matching control failure permits a limited result.
        probe = browser.new_page(viewport={"width": 640, "height": 320}, device_scale_factor=1)
        try:
            probe.set_content("""<!doctype html><style>
              body{margin:0;background:white}
              #stripes{position:fixed;inset:0;background:repeating-linear-gradient(90deg,black 0 8px,white 8px 16px)}
              #glass{position:fixed;inset:0 0 auto;height:56px;background:rgba(27,32,38,.76);-webkit-backdrop-filter:blur(24px);backdrop-filter:blur(24px)}
              </style><div id="stripes"></div><header id="glass"></header>""")
            supports = probe.evaluate(
                "CSS.supports('backdrop-filter','blur(1px)')||CSS.supports('-webkit-backdrop-filter','blur(1px)')"
            )
            if not supports:
                print(f"[NOTICE] {engine}: CSS blur unsupported; opaque fallback required")
                return "OPAQUE_FALLBACK"
            glass = probe.locator("#glass")
            probe.wait_for_timeout(200)
            blurred = self.deviation(probe, glass)
            probe.add_style_tag(
                content="#glass{backdrop-filter:none!important;-webkit-backdrop-filter:none!important}"
            )
            probe.wait_for_timeout(150)
            raw = self.deviation(probe, glass)
            print(f"[REFERENCE] {engine}: blurred={blurred:.2f} raw={raw:.2f}")
            self.assertGreater(raw, 20, (engine, blurred, raw))
            if blurred < raw * 0.6:
                return "VERIFIED"
            if engine == "firefox" and abs(blurred - raw) <= 1:
                print(
                    "[NOTICE] Firefox reference also omits blur in screenshot; live optical blur unverified. Require conservative tint and pixel safety."
                )
                return "FIREFOX_CAPTURE_LIMITATION"
            self.fail(f"Unexpected capture/reference failure: {engine} {blurred=} {raw=}")
        finally:
            probe.close()

    def assert_glass_pixels(self, page, element, visual, *, bottom):
        page.set_viewport_size({"width": 390 if bottom else 1440, "height": 844})
        selector = "[data-mobile-nav]" if bottom else "[data-site-header]"
        # Hide foreground labels only during the pixel probe; geometry above used
        # the real controls. Sample page content behind both actual glass bars.
        style = page.add_style_tag(
            content="main.workspace-content {min-height:1800px!important;background:repeating-linear-gradient(90deg,black 0 8px,white 8px 16px)!important;} main.workspace-content > * {visibility:hidden!important;} "
            + selector
            + " > * {visibility:hidden!important;}"
        )
        try:
            page.evaluate("scrollTo(0,200)")
            page.wait_for_timeout(200)
            self.assertGreaterEqual(page.evaluate("scrollY"), 199)
            box = element.bounding_box()
            self.assertIsNotNone(box)
            if bottom:
                self.assertLessEqual(abs(box["y"] + box["height"] - 844), 1)
            else:
                self.assertLessEqual(abs(box["y"]), 1)
            blurred = self.deviation(page, element)
            if visual == "OPAQUE_FALLBACK":
                self.assertLessEqual(blurred, 1.5, (selector, blurred))
                return
            self.assertEqual(
                element.evaluate(
                    "e=>{const s=getComputedStyle(e,'::before');return s.backdropFilter||s.webkitBackdropFilter}"
                ),
                "blur(24px)",
            )
            off = page.add_style_tag(
                content=selector
                + "::before {backdrop-filter:none!important;-webkit-backdrop-filter:none!important}"
            )
            try:
                page.wait_for_timeout(150)
                raw = self.deviation(page, element)
            finally:
                off.evaluate("el=>el.remove()")
            print(f"[PIXELS] {selector}: blurred={blurred:.2f} raw={raw:.2f} mode={visual}")
            self.assertGreater(raw, 4, (selector, blurred, raw))
            if visual == "FIREFOX_CAPTURE_LIMITATION":
                # 6% maximum background contribution: a black/white stripe
                # cannot produce prominent ghost text even without actual blur.
                self.assertLessEqual(raw, 9, (selector, blurred, raw))
                self.assertLessEqual(blurred, 9, (selector, blurred, raw))
                self.assertTrue(
                    element.evaluate(
                        "e=>getComputedStyle(e,'::before').backgroundColor.endsWith(', 0.94)')"
                    )
                )
            else:
                self.assertLess(blurred, raw * 0.6, (selector, blurred, raw))
        finally:
            style.evaluate("el=>el.remove()")
            page.evaluate("scrollTo(0,0)")
