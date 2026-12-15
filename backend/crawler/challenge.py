import re


class HumanVerification(ValueError):
    def __init__(self, url):
        self.url = url
        super().__init__("网站需要人工验证，请在下载管理中打开验证窗口。")


class VerificationInterrupted(ValueError):
    pass


def check_access(url, soup, challenge_header=False):
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if (soup.select_one('input[type="password"]:not(.topbar-login input), .paywall') or
            re.search(r"^(?:请先)?登[录入](?:$|\s|[-|：:])|登录后阅读|付费阅读|Access Denied", title, re.I)):
        raise ValueError("遇到访问限制，已停止")
    if (challenge_header or soup.select_one(
            '#captcha, #challenge-stage, form#challenge-form, '
            'form#captcha-form input[name="GOEDGE_WAF_CAPTCHA_CODE"]') or
            re.search(r"验证码|人机验证|真人验证|Just a moment|Verify (?:that )?you are human", title, re.I) or
            any(h.get_text(" ", strip=True) in ("正在进行安全验证", "请验证您是真人")
                for h in soup.select("h1, h2"))):
        raise HumanVerification(url)
