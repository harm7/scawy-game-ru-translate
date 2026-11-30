"""A portable GUI for the Steam translation installer."""

from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, font, ttk

from .installer import install, status, uninstall
from .localization import BUILD
from .steam import discover


class InstallerWindow:
    def __init__(self, root, initial=None):
        self.root = root
        root.title('Scawy Game · Русский перевод')
        root.minsize(570, 270)
        root.geometry('660x300')
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        body = ttk.Frame(root, padding=24)
        body.grid(sticky='ew')
        body.columnconfigure(0, weight=1)
        self.heading = font.nametofont('TkDefaultFont').copy()
        self.heading.configure(size=18, weight='bold')
        ttk.Label(body, text='Scawy Game', font=self.heading).grid(sticky='w')
        ttk.Label(body, text=f'Russian translation for Steam build {BUILD}').grid(sticky='w', pady=(4, 18))
        ttk.Label(body, text='Game folder').grid(sticky='w')
        self.folder = tk.StringVar(value=initial or '')
        self.location = ttk.Combobox(body, textvariable=self.folder)
        self.location.grid(row=3, column=0, sticky='ew', pady=(5, 0))
        self.location.bind('<<ComboboxSelected>>', lambda _: self.inspect())

        self.browse = ttk.Button(body, text='Browse…', command=self.choose)
        self.browse.grid(row=3, column=1, padx=(8, 0), pady=(5, 0))
        self.message = tk.StringVar()
        ttk.Label(body, textvariable=self.message, wraplength=500, justify='left').grid(
            row=4, column=0, columnspan=2, sticky='w', pady=(14, 18)
        )

        actions = ttk.Frame(body)
        actions.grid(row=5, column=0, columnspan=2, sticky='ew')
        self.remove = ttk.Button(actions, text='Remove Russian', command=lambda: self.run(uninstall))
        self.remove.pack(side='right')
        self.apply = ttk.Button(actions, text='Install Russian', command=lambda: self.run(install))
        self.apply.pack(side='right', padx=(0, 8))
        self.result = SimpleQueue()
        self.busy = False
        self.folder.trace_add('write', lambda *_: self.update_buttons())
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(30, self.autodetect)

    def autodetect(self):
        locations = [str(path) for path in discover()]
        self.location.configure(values=locations)
        if not self.folder.get() and locations:
            self.folder.set(locations[0])
        self.inspect()

    def choose(self):
        current = Path(self.folder.get()).expanduser()
        selected = filedialog.askdirectory(parent=self.root, mustexist=True,
                                           initialdir=str(current if current.is_dir() else Path.home()))
        if selected:
            self.folder.set(selected)
            self.inspect()

    def inspect(self):
        self.update_buttons()
        path = self.folder.get()
        if not path:
            self.message.set('Steam did not find Scawy Game. Browse to its installation folder.')
            return
        try:
            self.message.set(status(path))
        except (OSError, ValueError) as error:
            self.message.set(str(error))

    def update_buttons(self):
        mode = 'normal' if self.folder.get() and not self.busy else 'disabled'
        self.apply.configure(state=mode)
        self.remove.configure(state=mode)
        self.location.configure(state='disabled' if self.busy else 'normal')
        self.browse.configure(state='disabled' if self.busy else 'normal')

    def run(self, action):
        folder = self.folder.get()
        self.busy = True
        self.update_buttons()
        self.message.set('Updating the Steam installation…')

        def work():
            try:
                self.result.put(action(folder))
            except (OSError, ValueError) as error:
                self.result.put(str(error))
            except Exception as error:
                self.result.put(f'Could not process the game files: {error}')

        Thread(target=work, daemon=True).start()
        self.root.after(80, self.poll)

    def poll(self):
        try:
            result = self.result.get_nowait()
        except Empty:
            self.root.after(80, self.poll)
            return
        self.busy = False
        self.update_buttons()
        self.message.set(result)

    def close(self):
        if not self.busy:
            self.root.destroy()


def open_window(directory=None):
    root = tk.Tk()
    InstallerWindow(root, directory)
    root.mainloop()
