import time

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
)
from selenium.webdriver.support import expected_conditions as EC


def safe_click(driver, wait, locator, attempts=4, delay=0.6):
    """wait.until(clickable) + click, riding out the same race every
    Ascendum/AdvanceTrack task hits: EC.element_to_be_clickable only confirms
    the target is visible+enabled, not that nothing else is stacked on top of
    it -- these portals show a transient loading overlay (Angular's own
    "ngx-overlay", Kendo's "k-loading-mask") right after navigation or an
    async action, and it can still be fading out at the exact instant the
    native click fires, intercepting it (ElementClickInterceptedException).

    Re-locates the element on every attempt (not just re-clicking the same
    stale reference) since the overlay disappearing is often itself an
    Angular re-render that can invalidate the original element. After
    `attempts` tries, falls back to a JS click, which bypasses the browser's
    own hit-testing and so can't be intercepted by an overlay at all -- the
    same fallback already used for the AdvanceTrack Partner Jobs export
    button, now shared instead of duplicated per-task.
    """
    last_exc = None
    element = None
    for _ in range(attempts):
        try:
            element = wait.until(EC.element_to_be_clickable(locator))
            element.click()
            return element
        except (ElementClickInterceptedException, StaleElementReferenceException) as e:
            last_exc = e
            time.sleep(delay)

    if element is not None:
        driver.execute_script("arguments[0].click();", element)
        return element
    raise last_exc
