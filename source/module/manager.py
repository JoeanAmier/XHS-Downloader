from http.cookies import SimpleCookie
from os import utime
from pathlib import Path
from re import compile, sub
from shutil import move, rmtree
from typing import TYPE_CHECKING, get_args

from curl_cffi.requests import AsyncSession, BrowserTypeLiteral, Cookies, get
from curl_cffi.requests.exceptions import RequestException, Timeout

from source.expansion import remove_empty_directories

from ..translation import _
from .static import HEADERS, IMPERSONATE, WARNING
from .tools import get_site_referer, logging

if TYPE_CHECKING:
    from ..expansion import Cleaner

__all__ = ["Manager"]


class Manager:
    COOKIE_DOMAINS = (
        ".xhslink.com",
        ".xhslink.cn",
        ".xiaohongshu.com",
        ".rednote.com",
    )
    NAME = compile(r"[^\u4e00-\u9fffa-zA-Z0-9-_！？，。；：“”（）《》]")
    NAME_KEYS = (
        "收藏数量",
        "评论数量",
        "分享数量",
        "点赞数量",
        "作品标签",
        "作品ID",
        "作品标题",
        "作品描述",
        "作品类型",
        "发布时间",
        "最后更新时间",
        "作者昵称",
        "作者ID",
    )
    NO_PROXY = {
        "http://": None,
        "https://": None,
    }
    SEPARATE = "_"
    WEB_ID = r"(?:^|; )webId=[^;]+"
    WEB_SESSION = r"(?:^|; )web_session=[^;]+"

    def __init__(
        self,
        root: Path,
        path: str,
        folder: str,
        name_format: str,
        chunk: int,
        impersonate: str,
        cookie: str,
        proxy: str | None,
        proxy_download: bool,
        timeout: int,
        retry: int,
        avg_delay: float,
        record_data: bool,
        image_format: str,
        image_download: bool,
        video_download: bool,
        cover_download: bool,
        live_download: bool,
        video_preference: str,
        download_record: bool,
        folder_mode: bool,
        author_archive: bool,
        write_mtime: bool,
        script_server: bool,
        note_format: str,
        cleaner: "Cleaner",
        print_object,
        album_download_mode: str = "images",
        image_quality: int = 0,
    ):
        self.print = print_object
        self.root = root
        self.cleaner = cleaner
        self.temp = root.joinpath("Temp")
        self.path = self.__check_path(path)
        self.folder = self.__check_folder(folder)
        self.compatible()
        self.blank_headers = HEADERS.copy()
        self.impersonate = self.__check_impersonate(impersonate)
        self.retry = self.__check_integer(retry, 5, 0)
        self.avg_delay = self.__check_float(avg_delay, 6.0, 0.1)
        self.chunk = self.__check_integer(chunk, 2 * 1024 * 1024, 1024 * 1024)
        self.name_format = self.__check_name_format(name_format)
        self.record_data = self.check_bool(record_data, False)
        self.image_format = self.__check_image_format(image_format)
        self.image_quality = self.check_image_quality(image_quality)
        self.folder_mode = self.check_bool(folder_mode, False)
        self.download_record = self.check_bool(download_record, True)
        self.timeout = self.__check_integer(timeout, 10, 1)
        self.proxy_tip = None
        self.proxy_download = self.check_bool(proxy_download, False)
        self.proxy = self.__check_proxy(proxy)
        self.print_proxy_tip()
        self.request_client = AsyncSession(
            headers=self.blank_headers,
            cookies=self.cookie_str_to_cookies(cookie),
            timeout=self.timeout,
            verify=False,
            allow_redirects=True,
            proxy=self.proxy,
            impersonate=self.impersonate,
        )
        self.download_client = AsyncSession(
            timeout=self.timeout,
            verify=False,
            allow_redirects=True,
            proxy=self.proxy if self.proxy_download else None,
            impersonate=self.impersonate,
        )
        self.image_download = self.check_bool(image_download, True)
        self.video_download = self.check_bool(video_download, True)
        self.album_download_mode = self.check_album_download_mode(album_download_mode)
        self.cover_download = self.check_bool(cover_download, False)
        self.video_preference = self.check_video_preference(video_preference)
        self.live_download = self.check_bool(live_download, True)
        self.author_archive = self.check_bool(author_archive, False)
        self.write_mtime = self.check_bool(write_mtime, False)
        self.script_server = self.check_bool(script_server, False)
        self.note_format = self.__check_note_format(note_format)
        self.create_folder()

    def __check_path(self, path: str) -> Path:
        if not path:
            return self.root
        if (r := Path(path)).is_dir():
            return r
        return r if (r := self.__check_root_again(r)) else self.root

    def __check_folder(self, folder: str) -> Path:
        folder = self.cleaner.filter_name(folder, default="Download")
        return self.path.joinpath(folder)

    @staticmethod
    def __check_root_again(root: Path) -> None | Path:
        if root.parent.is_dir():
            root.mkdir(exist_ok=True)
            return root
        return None

    @staticmethod
    def __check_image_format(image_format) -> str:
        if (i := image_format.lower()) in {
            "auto",
            "png",
            "webp",
            "jpeg",
            "heic",
            "avif",
        }:
            return i
        return "jpeg"

    @staticmethod
    def check_image_quality(value: int) -> int:
        if type(value) is int and 0 <= value <= 100:
            return value
        return 0

    @staticmethod
    def is_exists(path: Path) -> bool:
        return path.exists()

    @staticmethod
    def delete(path: Path):
        if path.exists():
            path.unlink()

    @staticmethod
    def archive(root: Path, name: str, folder_mode: bool) -> Path:
        return root.joinpath(name) if folder_mode else root

    @classmethod
    def move(
        cls,
        temp: Path,
        path: Path,
        mtime: int = None,
        rewrite: bool = False,
    ):
        move(temp.resolve(), path.resolve())
        if rewrite and mtime:
            cls.update_mtime(path.resolve(), mtime)

    @staticmethod
    def update_mtime(file: Path, mtime: int):
        utime(file, (mtime, mtime))

    def __clean(self):
        rmtree(self.temp.resolve())

    def filter_name(self, name: str) -> str:
        name = self.NAME.sub("_", name)
        return sub(r"_+", "_", name).strip("_")

    @staticmethod
    def check_bool(value: bool, default: bool) -> bool:
        return value if isinstance(value, bool) else default

    @staticmethod
    def check_album_download_mode(value: str) -> str:
        return value if value in ("images", "video") else "images"

    @staticmethod
    def __check_integer(value: int, default: int, minimum: int) -> int:
        """将配置中的整数参数限制在下载器可接受的范围内。"""

        try:
            return max(minimum, value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def __check_float(value: float, default: float, minimum: float) -> float:
        """将配置中的浮点数参数限制在下载器可接受的范围内。"""

        try:
            return max(minimum, float(value))
        except (TypeError, ValueError):
            return default

    async def close(self):
        await self.request_client.close()
        await self.download_client.close()
        # self.__clean()
        remove_empty_directories(self.root)
        remove_empty_directories(self.folder)

    def __check_name_format(self, format_: str) -> str:
        keys = format_.split()
        return next(
            ("发布时间 作者昵称 作品标题" for key in keys if key not in self.NAME_KEYS),
            format_,
        )

    @staticmethod
    def check_video_preference(preference: str) -> str:
        if preference in {"resolution", "bitrate", "size"}:
            return preference
        return "resolution"

    @staticmethod
    def __check_note_format(note_format: str) -> str:
        if note_format in {"txt", "md", "all"}:
            return note_format
        return ""

    def __check_proxy(
        self,
        proxy: str | None,
        url="https://www.xiaohongshu.com/explore",
    ) -> str | None:
        if proxy:
            try:
                response = get(
                    url,
                    timeout=self.timeout,
                    impersonate=self.impersonate,
                    proxy=proxy,
                )
                response.raise_for_status()
                self.proxy_tip = (_("代理 {0} 测试成功").format(proxy),)
                return proxy
            except Timeout:
                self.proxy_tip = (
                    _("代理 {0} 测试超时").format(proxy),
                    WARNING,
                )
            except RequestException as e:
                self.proxy_tip = (
                    _("代理 {0} 测试失败：{1}").format(
                        proxy,
                        e,
                    ),
                    WARNING,
                )
        return None

    def get_headers(
        self,
        url: str = "",
    ) -> dict:
        headers = self.blank_headers.copy()
        headers["referer"] = get_site_referer(url)
        return headers

    def __check_impersonate(self, impersonate: str) -> str:
        if impersonate in get_args(BrowserTypeLiteral):
            return impersonate
        logging(
            self.print,
            _("impersonate 参数错误，使用默认值: {0}").format(IMPERSONATE),
            WARNING,
        )
        return IMPERSONATE

    def print_proxy_tip(
        self,
    ) -> None:
        if self.proxy_tip:
            logging(self.print, *self.proxy_tip)

    @classmethod
    def clean_cookie(cls, cookie_string: str) -> str:
        return cls.delete_cookie(
            cookie_string,
            (
                cls.WEB_ID,
                cls.WEB_SESSION,
            ),
        )

    @classmethod
    def delete_cookie(cls, cookie_string: str, patterns: list | tuple) -> str:
        for pattern in patterns:
            # 使用空字符串替换匹配到的部分
            cookie_string = sub(pattern, "", cookie_string)
        # 去除多余的分号和空格
        cookie_string = sub(r";\s*$", "", cookie_string)  # 删除末尾的分号和空格
        cookie_string = sub(r";\s*;", ";", cookie_string)  # 删除中间多余分号后的空格
        return cookie_string.strip("; ")

    def create_folder(
        self,
    ):
        self.folder.mkdir(exist_ok=True)
        self.temp.mkdir(exist_ok=True)

    def compatible(
        self,
    ):
        if (
            self.path == self.root
            and (old := self.path.parent.joinpath(self.folder.name)).exists()
            and not self.folder.exists()
        ):
            move(old, self.folder)

    @staticmethod
    def cookie_str_to_dict(cookie_str: str) -> dict:
        cookie = SimpleCookie()
        cookie.load(cookie_str)
        return {key: morsel.value for key, morsel in cookie.items()}

    @classmethod
    def cookie_str_to_cookies(cls, cookie_str: str) -> Cookies:
        values = cls.cookie_str_to_dict(cookie_str)
        cookies = Cookies()
        for domain in cls.COOKIE_DOMAINS:
            for name, value in values.items():
                cookies.set(
                    name,
                    value,
                    domain=domain,
                    path="/",
                    secure=True,
                )
        return cookies
