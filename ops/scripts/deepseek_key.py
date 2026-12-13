"""Manage a single local Windows credential, never print its value."""

import argparse
from getpass import getpass

from app.core.deepseek_key import TARGET, stored_key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["set", "status", "delete"])
    parser.add_argument("--gui", action="store_true")
    args = parser.parse_args()
    try:
        import win32cred
    except ImportError:
        raise SystemExit("需要 Windows 和 pywin32。") from None
    if args.action == "status":
        print("已保存" if stored_key() else "未保存")
        return
    if args.action == "delete":
        if stored_key():
            win32cred.CredDelete(TARGET, win32cred.CRED_TYPE_GENERIC)
        print("已清除项目凭据")
        return
    if args.gui:
        import tkinter as tk
        from tkinter import messagebox, simpledialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        value = simpledialog.askstring(
            "神农智鉴 · 保存 DeepSeek 密钥",
            "请输入 API Key，保存至当前用户的 Windows 凭据管理器。\n仅供本机项目调用，取消则不保存。",
            show="*",
            parent=root,
        )
        if value is None:
            return
    else:
        value = getpass("DeepSeek API Key: ")
    key = value.strip()
    if (
        not key.startswith("sk-")
        or len(key) < 16
        or not key.isascii()
        or not key.isprintable()
        or " " in key
    ):
        if args.gui:
            messagebox.showerror(
                "未保存", "密钥格式有误，请检查后重新输入。", parent=root
            )
        raise SystemExit("密钥格式有误，未保存")
    win32cred.CredWrite(
        {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": TARGET,
            "UserName": "DeepSeek",
            "CredentialBlob": key,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        },
        0,
    )
    if stored_key() != key:
        raise SystemExit("凭据读取校验失败")
    if args.gui:
        messagebox.showinfo(
            "神农智鉴", "已保存并验证本地读取。重新启动项目服务即可使用。", parent=root
        )
    print("已保存并验证本地读取")


if __name__ == "__main__":
    main()
