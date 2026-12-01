"""体育强鲸的 Windows 桌面入口。"""

import contextlib
import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageOps, ImageTk

import fill_exam

APP_NAME = "体育强鲸"
GITHUB_URL = "https://github.com/Jsuperster/PETool-for-CQUPT"
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
BUNDLED_BROWSERS = RESOURCE_DIR / "ms-playwright"
BANK_NAME = "体育题库.xlsx"
BG = "#F7F5F0"
INK = "#1D2843"
MUTED = "#4E5B71"
ACCENT = "#334977"
ERROR = "#A13B38"
FONT = "Microsoft YaHei UI"


class SportsExamApp:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title(APP_NAME)
        root.configure(bg=BG)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        icon = RESOURCE_DIR / "app_icon.ico"
        if sys.platform == "win32" and icon.is_file():
            root.iconbitmap(default=str(icon))

        self.scale = root.winfo_fpixels("1i") / 96
        self.account = tk.StringVar()
        self.password = tk.StringVar()
        self.status = tk.StringVar()
        self.events = queue.SimpleQueue()
        self.stop_event = threading.Event()
        self.running = False
        self.reviewing = False
        self.closing = False
        self.spinner_job = None
        self.images = []

        self.build_ui()
        root.update_idletasks()
        x = max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)
        y = max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 2)
        root.geometry(f"+{x}+{y}")
        root.deiconify()
        self.account_entry.focus_set()
        root.after(60, self.read_events)

    def px(self, value):
        return round(value * self.scale)

    def photo(self, image):
        photo = ImageTk.PhotoImage(image, master=self.root)
        self.images.append(photo)
        return photo

    def rounded_photo(self, image, radius):
        width, height = image.size
        mask = Image.new("L", (width * 3, height * 3))
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, width * 3 - 1, height * 3 - 1), self.px(radius) * 3, fill=255
        )
        image.putalpha(mask.resize(image.size, Image.Resampling.LANCZOS))
        return self.photo(image)

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "Whale.TEntry", background="#FFFFFF", fieldbackground="#FFFFFF",
            foreground=INK, insertcolor=INK, bordercolor="#D5D9E1",
            lightcolor="#FFFFFF", darkcolor="#FFFFFF", padding=self.px(10),
        )
        style.map(
            "Whale.TEntry", bordercolor=[("focus", ACCENT)],
            fieldbackground=[("disabled", "#EBEAE7")],
            foreground=[("disabled", MUTED)],
        )

        def button_image(color):
            return self.rounded_photo(Image.new("RGBA", (self.px(32), self.px(32)), color), 8)

        style.element_create(
            "Whale.button", "image", button_image(ACCENT),
            ("disabled", button_image("#666E80")),
            ("pressed", button_image("#243656")),
            ("active", button_image("#405A8F")),
            border=self.px(10), sticky="nsew",
        )
        style.layout("Whale.TButton", [(
            "Whale.button", {"sticky": "nsew", "children": [(
                "Button.focus", {"sticky": "nsew", "children": [(
                    "Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": ""})
                    ]}
                )]}
            )]}
        )])
        style.configure(
            "Whale.TButton", background=BG, foreground="white", focuscolor="#CFD9F0",
            font=(FONT, 11, "bold"), padding=(self.px(14), self.px(6)),
        )
        style.map("Whale.TButton", foreground=[("disabled", "white")])
        style.configure(
            "GitHub.TButton", background=BG, foreground=ACCENT,
            font=("Segoe UI", 10, "bold"), borderwidth=0, padding=self.px(5),
        )
        style.map("GitHub.TButton", background=[("active", "#E8EAF1")])

    def build_ui(self):
        px = self.px
        self.configure_styles()
        body = tk.Frame(self.root, bg=BG, padx=px(34), pady=px(34))
        body.pack()

        with Image.open(RESOURCE_DIR / "封面.jpg") as file:
            cover = ImageOps.fit(
                ImageOps.exif_transpose(file).convert("RGBA"),
                (px(280), px(284)), Image.Resampling.LANCZOS,
            )
        tk.Label(body, image=self.rounded_photo(cover, 16), bg=BG, borderwidth=0).grid(
            row=0, column=0, padx=(0, px(42)), sticky="n"
        )

        form = tk.Frame(body, bg=BG)
        form.grid(row=0, column=1, sticky="new")
        form.columnconfigure(0, minsize=px(304), weight=1)
        header = tk.Frame(form, bg=BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, px(18)))
        tk.Label(header, text=APP_NAME, font=(FONT, 24, "bold"), fg=INK, bg=BG).pack(side="left")
        github_button = ttk.Button(
            header, text="GitHub ↗", style="GitHub.TButton", cursor="hand2",
            command=self.open_github,
        )
        github_button.pack(side="right")
        github_button.bind("<Return>", lambda _event: self.open_github())
        self.account_entry = self.add_field(form, 1, "账号", self.account)
        self.password_entry = self.add_field(form, 3, "密码", self.password, show="\u2022")
        self.button = ttk.Button(
            form, text="运行", style="Whale.TButton", cursor="hand2", command=self.on_button
        )
        self.button.grid(row=5, column=0, sticky="ew", pady=(px(4), 0))
        self.account_entry.bind("<Return>", lambda _event: self.password_entry.focus_set())
        self.password_entry.bind("<Return>", lambda _event: self.start_run())
        self.button.bind("<Return>", lambda _event: self.on_button())

        feedback = tk.Frame(form, bg=BG)
        feedback.grid(row=6, column=0, sticky="ew", pady=(px(8), 0))
        self.spinner = tk.Label(feedback, bg=BG, borderwidth=0)
        self.status_label = tk.Label(
            feedback, textvariable=self.status, fg=MUTED, bg=BG,
            font=(FONT, 9), justify="left", wraplength=px(282),
        )
        self.status_label.pack(side="left")
        self.spinner_frames = []
        size = px(16)
        for phase in range(0, 360, 30):
            frame = Image.new("RGBA", (size * 3, size * 3))
            ImageDraw.Draw(frame).arc(
                (3, 3, size * 3 - 4, size * 3 - 4), phase, phase + 255,
                fill=ACCENT, width=max(1, px(2) * 3),
            )
            self.spinner_frames.append(self.photo(frame.resize((size, size), Image.Resampling.LANCZOS)))

    def add_field(self, form, row, text, variable, **kwargs):
        tk.Label(form, text=text, font=(FONT, 10, "bold"), fg=INK, bg=BG).grid(
            row=row, column=0, sticky="w", pady=(0, self.px(5))
        )
        field = ttk.Entry(form, width=1, textvariable=variable, font=(FONT, 11),
                          style="Whale.TEntry", **kwargs)
        field.grid(row=row + 1, column=0, sticky="ew", pady=(0, self.px(13)))
        return field

    def set_status(self, message, *, spinning=False, error=False):
        self.status.set(message)
        self.status_label.configure(fg=ERROR if error else MUTED)
        if spinning and self.spinner_job is None:
            self.spinner.pack(side="left", before=self.status_label, padx=(0, self.px(6)))
            self.animate(0)
        elif not spinning and self.spinner_job is not None:
            self.root.after_cancel(self.spinner_job)
            self.spinner_job = None
            self.spinner.pack_forget()

    def animate(self, index):
        self.spinner.configure(image=self.spinner_frames[index])
        self.spinner_job = self.root.after(65, self.animate, (index + 1) % len(self.spinner_frames))

    def open_github(self):
        if not webbrowser.open_new_tab(GITHUB_URL):
            messagebox.showerror(APP_NAME, f"无法打开浏览器。\n{GITHUB_URL}", parent=self.root)

    def on_button(self):
        if not self.running:
            self.start_run()
        elif not self.reviewing or messagebox.askyesno(
            APP_NAME, "结束会话会关闭浏览器。确定结束吗？", parent=self.root
        ):
            self.stop_run()

    def start_run(self):
        if self.running:
            return
        account, password = self.account.get().strip(), self.password.get()
        if not account:
            self.set_status("请输入账号。", error=True)
            self.account_entry.focus_set()
            return
        if not password:
            self.set_status("请输入密码。", error=True)
            self.password_entry.focus_set()
            return

        self.password.set("")
        self.running = True
        self.stop_event.clear()
        self.account_entry.state(["disabled"])
        self.password_entry.state(["disabled"])
        self.button.configure(text="停止")
        self.set_status("正在打开浏览器…", spinning=True)
        args = SimpleNamespace(
            cdp=None, channel=None, reuse_login=False, slow_mo=0, delay=120,
            wait=900, url=fill_exam.PORTAL_URL, dump=False, dry_run=False, max=0,
            login_username=account, login_password=password, stop_event=self.stop_event,
            captcha_provider=lambda _prompt: "",
            bundled_browsers=BUNDLED_BROWSERS if getattr(sys, "frozen", False) else None,
        )
        threading.Thread(target=self.run_worker, args=(args,), daemon=True).start()

    def run_worker(self, args):
        error = ""
        try:
            bank_path = next((path for path in (
                RESOURCE_DIR / "data" / BANK_NAME, RESOURCE_DIR / "package_data" / BANK_NAME
            ) if path.is_file()), None)
            if bank_path is None:
                raise fill_exam.ExamRunError("题库文件缺失。请重新安装体育强鲸。")
            with open(os.devnull, "w", encoding="utf-8") as sink:
                with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                    try:
                        bank = fill_exam.load_bank(bank_path)
                    except SystemExit:
                        raise fill_exam.ExamRunError("无法读取题库。请重新安装体育强鲸。") from None
                    if not bank.count:
                        raise fill_exam.ExamRunError("题库为空。请重新安装体育强鲸。")
                    if not self.stop_event.is_set():
                        fill_exam.run_web(args, bank, on_status=lambda *event: self.events.put(event))
        except fill_exam.ExamRunError as exc:
            error = str(exc)
        except (Exception, SystemExit):
            error = "运行中断。请重新点击运行。"
        finally:
            args.login_password = None
            args.login_username = None
            self.events.put(("finished", error))

    def read_events(self):
        while not self.events.empty():
            event, *details = self.events.get_nowait()
            if event == "finished":
                if self.closing:
                    self.root.destroy()
                    return
                self.finish_run(details[0])
            elif not self.stop_event.is_set():
                if event == "login":
                    self.set_status("请在浏览器完成登录及验证码。", spinning=True)
                elif event == "learning":
                    self.set_status("正在打开在线学习的「学习园地」…", spinning=True)
                elif event == "exam":
                    self.set_status("正在查找「进入考试」。若有多个入口，请在浏览器选择。", spinning=True)
                elif event == "waiting_exam":
                    self.set_status("等待试卷加载…", spinning=True)
                elif event == "filling":
                    self.set_status("正在填答…", spinning=True)
                elif event == "review":
                    answered, total = details
                    self.reviewing = True
                    self.button.configure(text="结束会话")
                    self.set_status(f"已填答 {answered}/{total} 题，请在浏览器核对。")
        self.root.after(60, self.read_events)

    def stop_run(self):
        self.stop_event.set()
        self.button.state(["disabled"])
        self.button.configure(text="正在结束…")
        self.set_status("正在关闭浏览器…", spinning=True)

    def finish_run(self, error):
        if self.stop_event.is_set():
            error = ""
        self.running = self.reviewing = False
        self.set_status(error, error=bool(error))
        self.button.configure(text="运行")
        self.button.state(["!disabled"])
        self.account_entry.state(["!disabled"])
        self.password_entry.state(["!disabled"])
        self.password_entry.focus_set()

    def on_close(self):
        if self.closing:
            return
        if self.running:
            if not self.stop_event.is_set() and not messagebox.askyesno(
                APP_NAME, "退出应用会关闭浏览器。确定退出吗？", parent=self.root
            ):
                return
            self.closing = True
            self.stop_run()
        else:
            self.root.destroy()


def main():
    if BUNDLED_BROWSERS.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(BUNDLED_BROWSERS)
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    try:
        SportsExamApp(root)
    finally:
        if "_PYI_SPLASH_IPC" in os.environ:
            import pyi_splash

            if pyi_splash.is_alive():
                pyi_splash.close()
    root.mainloop()


if __name__ == "__main__":
    main()
