"""Quick authoring surface. Only the deployment page writes to the game."""
from __future__ import annotations

import json
import math
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import ImageOps, ImageTk

from idle_motion import LoopPreview, PRESETS, make_rig
from quick_skin import create_skin, load_image


class QuickStudio:
    def __init__(self, app, page, colors, drop_type=None):
        self.app, self.page, self.colors = app, page, colors
        self.paths = {}
        self.revision = 0
        self.source = self.result = None
        self.preview = self.photo = self.backdrop = None
        self.inputs = {}
        self.stamp = time.monotonic()
        self.phase, self.playing = 0, True
        self._timer = self._resize = None
        self.name = tk.StringVar()
        self.preset = tk.StringVar(value=next(iter(PRESETS)))
        self.pack = tk.StringVar()
        self.status = tk.StringVar(value="先选一张立绘，或从已有皮肤生成独立副本。")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        stage = ttk.Frame(page, style="Alt.TFrame")
        stage.grid(row=0, column=0, sticky="nsew")
        self.canvas = tk.Canvas(stage, width=340, height=300, highlightthickness=0,
                                bg="#101e25", cursor="hand2")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._schedule)
        self.canvas.bind("<Button-1>", lambda _: self.choose("character"))
        if drop_type:
            self.canvas.drop_target_register(drop_type)
            self.canvas.dnd_bind("<<Drop>>", self.drop)
        self.drop_type = drop_type
        player = ttk.Frame(stage, style="Alt.TFrame", padding=(12, 6))
        player.pack(fill="x")
        self.play = ttk.Button(player, text="暂停", width=6, command=self.toggle)
        self.play.pack(side="left")
        self.time = ttk.Label(player, text="待机预览", style="Alt.TLabel", width=15, anchor="e")
        self.time.pack(side="right")
        self.timeline = ttk.Scale(player, from_=0, to=1)
        self.timeline.pack(side="left", fill="x", expand=True, padx=12)
        self.timeline.configure(command=self.seek)

        frame = ttk.Frame(page, width=460)
        frame.grid(row=0, column=1, sticky="ns", padx=(20, 0))
        # Keep the action rail visible even on 720p / scaled Windows desktops.
        frame.grid_propagate(False)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        scroller = tk.Canvas(frame, highlightthickness=0, bg=colors["panel"], width=436)
        scroller.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=scroller.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        scroller.configure(yscrollcommand=scroll.set)
        form = ttk.Frame(scroller, padding=(1, 0, 14, 4))
        window = scroller.create_window(0, 0, anchor="nw", window=form)
        scroller.bind("<Configure>", lambda e: scroller.itemconfigure(window, width=e.width))
        form.bind("<Configure>", lambda _: scroller.configure(scrollregion=scroller.bbox("all")))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="一张立绘，做成动态皮肤", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(form, text="透明 PNG 或纯色底图  ·  自动绑骨、生成待机和静态图",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=4, sticky="w", pady=(3, 12))
        ttk.Label(form, text="起点").grid(row=2, column=0, sticky="w")
        self.source_box = ttk.Combobox(form, textvariable=self.pack, state="readonly", width=20)
        self.source_box.grid(row=2, column=1, columnspan=3, sticky="ew", pady=(0, 7))
        self.source_box.bind("<<ComboboxSelected>>", self.use_source)
        for row, (key, title, label) in enumerate((
                ("character", "立绘", "＋  选择人物"),
                ("background", "背景", "＋  可选 · 留空沿用游戏背景"),
                ("small_icon", "头像", "＋  可选 · 默认截取上半身")), 3):
            ttk.Label(form, text=title).grid(row=row, column=0, sticky="w", padx=(0, 14))
            pick = ttk.Button(form, text=label, width=20, command=lambda k=key: self.choose(k))
            pick.grid(row=row, column=1, sticky="ew", pady=3)
            if drop_type:
                pick.drop_target_register(drop_type)
                pick.dnd_bind("<<Drop>>", lambda e, k=key: self.drop(e, k))
            library = ttk.Button(form, text="素材库", command=lambda k=key: self.choose(k, True))
            library.grid(row=row, column=2, padx=4)
            clear = ttk.Button(form, text="×", width=2, command=lambda k=key: self.set_input(k, None))
            clear.grid(row=row, column=3)
            self.inputs[key] = pick, library, clear, label

        ttk.Separator(form).grid(row=6, column=0, columnspan=4, sticky="ew", pady=14)
        self.hero = ttk.Combobox(form, state="readonly")
        self.hero.bind("<<ComboboxSelected>>", self.invalidate)
        motion = ttk.Combobox(form, values=tuple(PRESETS), textvariable=self.preset, state="readonly")
        motion.bind("<<ComboboxSelected>>", self.changed)
        for row, (title, widget) in enumerate((("职业", self.hero), ("动作", motion),
                                               ("名称", ttk.Entry(form, textvariable=self.name))), 7):
            ttk.Label(form, text=title).grid(row=row, column=0, sticky="w")
            widget.grid(row=row, column=1, columnspan=3, sticky="ew", pady=4)
        self.name.trace_add("write", self.invalidate)
        for widget in (form, *form.winfo_children()):
            if not isinstance(widget, ttk.Combobox):
                widget.bind("<MouseWheel>", lambda e: scroller.yview_scroll(-int(e.delta / 120), "units"))

        actions = ttk.Frame(frame, padding=(0, 10, 12, 0))
        actions.grid(row=1, column=0, sticky="ew")
        ttk.Label(actions, textvariable=self.status, wraplength=420, style="Muted.TLabel").pack(
            fill="x", pady=(0, 8))
        self.generate = ttk.Button(actions, text="一键生成并存入皮肤库", style="Accent.TButton",
                                   command=self.build, state="disabled")
        self.generate.pack(fill="x")
        self.next = ttk.Frame(actions)
        self.apply = ttk.Button(self.next, text="加入部署计划  →", style="Accent.TButton",
                                command=self.add_plan)
        self.apply.pack(side="left", fill="x", expand=True)
        ttk.Button(self.next, text="导出 ZIP", command=self.export).pack(side="right", padx=(6, 0))
        self.refresh()

    def refresh(self):
        self.sources = {"从图片新建": None}
        for path, label, workspace in self.app._pack_records():
            if workspace.visual_path("standing_overlay"):
                self.sources[f"{len(self.sources):02}   {label}"] = path
        self.source_box.configure(values=tuple(self.sources))
        path = str(self.source.directory) if self.source else ""
        self.pack.set(next((k for k, v in self.sources.items() if v == path), "从图片新建"))
        if self.source and self.pack.get() == "从图片新建":
            self.use_source()
        self.targets = {group["label"]: target for group in self.app._target_groups()
                        for _, _, target in group["targets"][:1]}
        self.hero.configure(values=tuple(self.targets))
        if self.targets and self.hero.get() not in self.targets:
            self.hero.current(0)

    def open_pack(self, path):
        self.refresh()
        label = next((k for k, v in self.sources.items() if path and v == path), None)
        if label:
            self.pack.set(label)
            self.use_source()
            self.app.pages.select(self.page)

    def use_source(self, *_):
        self.source = self.app.workspaces.get(self.sources.get(self.pack.get()))
        self.paths.clear()
        for pick, library, clear, label in self.inputs.values():
            for widget in (pick, library, clear):
                widget.configure(state="disabled" if self.source else "normal")
            pick.configure(text=label)
        self.hero.configure(state="disabled" if self.source else "readonly")
        if self.source:
            target = self.source.state["target"]
            label = next((key for key, item in self.targets.items()
                          if (item["hero"], item["skin"]) == (target["hero"], target["skin"])), "")
            self.hero.set(label)
            self.name.set(self.source.state["pack"]["name"] + " · 动态版")
            self.paths["character"] = self.source.visual_path("standing_overlay")
            for key, title in zip(self.inputs, ("沿用立绘", "沿用原皮肤", "沿用原皮肤")):
                self.inputs[key][0].configure(text=title)
        else:
            self.name.set("")
        animation = self.source.state.get("animation") if self.source else None
        if (animation or {}).get("generator") == "weighted-idle-v1":
            self.preset.set(animation.get("preset", "自然呼吸"))
            self.name.set(self.source.state["pack"]["name"])
            self.changed(review=True)
        else:
            self.changed()

    def drop(self, event, key="character"):
        files = self.page.tk.splitlist(event.data)
        if files and not self.app.busy:
            self.set_input(key, Path(files[0]))

    def choose(self, key, library=False):
        if self.app.busy:
            return
        path = (self.app._generator_choose_asset(key) if library else
                filedialog.askopenfilename(parent=self.page, title="选择图片",
                                           filetypes=[("图片", "*.png *.webp *.jpg *.jpeg *.bmp")]))
        if path:
            self.set_input(key, Path(path))

    def set_input(self, key, path):
        if self.source:
            self.source_box.current(0)
            self.use_source()
        button, _, _, default = self.inputs[key]
        self.paths.pop(key, None)
        if path:
            self.paths[key] = path
        button.configure(text=(path.name if len(path.name) < 21 else path.name[:16] + "…") if path else default)
        if key == "character":
            self.name.set(path.stem if path else "")
        self.changed()

    def invalidate(self, *_):
        self.revision += 1
        if self.result:
            self.status.set("参数已修改，再次生成会保留之前的版本。")
        self.result = None
        self.next.pack_forget()
        self.generate.pack(fill="x")
        self.generate.configure(state="normal" if self.preview else "disabled")

    def changed(self, *_, review=False):
        self.invalidate()
        self.preview = self.backdrop = self.art = None
        self.generate.configure(state="disabled")
        if self.paths.get("character"):
            try:
                if review:
                    path = self.source._resolve_payload_path("animation/skeleton.json")
                    self.rig = json.loads(path.read_text(encoding="utf-8"))
                    self.art = load_image(self.source._resolve_payload_path("animation/skeleton.png"))
                    LoopPreview(self.art, self.rig, (144, 192)).frame(0)
                else:
                    self.art = load_image(self.paths["character"], foreground=True)
                    self.rig = make_rig(self.art, self.preset.get())
                bg = self.source.visual_path("portrait_background") if self.source else self.paths.get("background")
                if bg:
                    self.backdrop = load_image(bg)
            except Exception as exc:
                self.art = None
                self.status.set(str(exc))
            else:
                self.generate.configure(state="normal")
                self.status.set("保留静态图和语音，另存为新皮肤。" if self.source else
                                "生成后自动入库，不会写入游戏。")
                if review:
                    self.result = self.source
                    self.generate.pack_forget()
                    self.next.pack(fill="x")
                    self.status.set("正在预览已保存的待机。更改动作可从原立绘生成新副本。")
        else:
            self.status.set("先选一张立绘，或从已有皮肤生成独立副本。")
        self.redraw()

    def _schedule(self, *_):
        if self._resize:
            self.page.after_cancel(self._resize)
        self._resize = self.page.after(100, self.redraw)

    def redraw(self):
        self._resize = None
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 40:
            return
        x, y, r = w // 2, h // 2, min(w, h) * .35
        if self.backdrop:
            self.bg = ImageTk.PhotoImage(ImageOps.fit(self.backdrop, (w, h)))
            c.create_image(x, y, image=self.bg)
        else:
            for f, color in ((1.12, "#2f4548"), (1, "#756344"), (.975, "#413f34"), (.85, "#304348")):
                c.create_oval(x-r*f, y-r*f, x+r*f, y+r*f, outline=color)
            for i in range(48):
                a = math.tau * i / 48
                radii = (r, r + (11 if i % 6 == 0 else 4))
                c.create_line(*(v for d in radii for v in (x + math.cos(a)*d, y + math.sin(a)*d)),
                              fill="#a88953" if i % 6 == 0 else "#584f40")
        if getattr(self, "art", None):
            self.preview = LoopPreview(self.art, self.rig, (w, h))
            self.actor = c.create_image(x, y)
            self.draw_frame()
        else:
            self.preview = None
            c.create_text(x, y-45, text="＋", font=("Microsoft YaHei UI", 29), fill="#edca87")
            c.create_text(x, y+7, text="选择一张人物立绘", font=("Microsoft YaHei UI", 15, "bold"), fill="#f6f3ec")
            c.create_text(x, y+42, text="点击这里" + ("，或将图片拖到此处" if self.drop_type else ""),
                          font=("Microsoft YaHei UI", 10), fill="#a6b7b7")
        c.create_text(18, 16, text="S T U D I O   /   I D L E", anchor="nw",
                      fill="#e6c284", font=("Segoe UI", 9, "bold"))
        self.activate()

    def activate(self):
        if self._timer:
            self.page.after_cancel(self._timer)
        self._timer = None
        self.stamp = time.monotonic()
        if self.preview and self.playing and self.app.pages.select() == str(self.page):
            self._timer = self.page.after(40, self.tick)

    def tick(self):
        self._timer = None
        if self.preview and self.playing and self.app.pages.select() == str(self.page):
            now = time.monotonic()
            self.phase = (self.phase + (now-self.stamp) / self.preview.seconds) % 1
            self.stamp = now
            self.draw_frame()
            self._timer = self.page.after(max(1, 40 - round((time.monotonic()-now)*1000)), self.tick)

    def draw_frame(self):
        self.photo = ImageTk.PhotoImage(self.preview.frame(self.phase))
        self.canvas.itemconfigure(self.actor, image=self.photo)
        self.timeline.set(self.phase)
        self.time.configure(text=f"{self.phase*self.preview.seconds:.1f} / {self.preview.seconds:.1f} s")

    def seek(self, value):
        if self.preview and abs(float(value) - self.phase) > .00001:
            self.phase = float(value)
            self.draw_frame()

    def toggle(self):
        self.playing = not self.playing
        self.play.configure(text="暂停" if self.playing else "播放")
        self.activate()

    def build(self):
        if self.app.busy:
            return
        target = self.targets.get(self.hero.get())
        if not target or not self.name.get().strip():
            self.status.set("请选择支持的职业并填写皮肤名称。")
            return
        options = dict(character=self.paths["character"], background=self.paths.get("background"),
                       icon=self.paths.get("small_icon"), name=self.name.get().strip(),
                       preset=self.preset.get(), source=self.source, adapter_id=target["adapter_id"],
                       game_dir=self.app.game_dir_override)
        self.status.set("正在生成骨骼、图集和静态图…")
        self.generate.configure(state="disabled")
        revision = self.revision
        self.app._background("正在生成动态皮肤…", lambda: create_skin(**options),
                             lambda result: self.done(result, revision))

    def done(self, result, revision):
        workspace, skipped = result
        app = self.app
        app.workspaces[str(workspace.directory)] = workspace
        app.asset_library.register_workspace(workspace)
        app.selected_pack_path = str(workspace.directory)
        app._save_settings()
        app._finish_action("", "", popup=False)
        self.refresh()
        if revision != self.revision:
            self.status.set("上一版已存入皮肤库。")
            return
        self.result = workspace
        self.generate.pack_forget()
        self.next.pack(fill="x")
        note = f"已入库  ·  {len(workspace.state['visual_slots'])} 项静态图 + 循环待机"
        if skipped:
            note += "；保留原版：" + "、".join(skipped)
        self.status.set(note)

    def export(self):
        self.app._export_workspace(self.result)

    def add_plan(self):
        self.app.plan_workspace(self.result)
