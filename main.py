import sys
import os

# Ensure current folder is in Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.app import main

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        import tkinter as tk
        from tkinter import messagebox
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Error Memulai Aplikasi",
                f"Aplikasi mengalami kendala saat dijalankan:\n\n{e}\n\nDetail:\n{traceback.format_exc()}"
            )
            root.destroy()
        except Exception:
            pass
        raise

