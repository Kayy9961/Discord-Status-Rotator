import os, json, time, threading, random, queue, requests, tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText
from io import BytesIO
from PIL import Image, ImageTk, ImageSequence
import websocket


ENABLE_GATEWAY = False
GATEWAY_URL = "wss://gateway.discord.gg/?v=10&encoding=json"
GATEWAY_INTENTS = 513
API_URL = "https://discord.com/api/v10/users/@me/settings"
DEFAULT_EMOJI_NAME = "status"
EMOJI_ICON_SIZE = 20


class DiscordGatewayClient:
    def __init__(self, token: str, intents: int, ui_callbacks):
        self.token = token
        self.intents = intents
        self.ui = ui_callbacks
        self.ws = None
        self.seq = None
        self.session_id = None
        self.heartbeat_interval = None
        self._hb_thread = None
        self._ws_thread = None
        self._stop_event = threading.Event()
        self._auto_reconnect = True

    def _send(self, payload: dict):
        try:
            if self.ws:
                self.ws.send(json.dumps(payload))
        except Exception as e:
            self.ui["log"](f"[send:error] {e}")

    def _heartbeat_loop(self):
        while not self._stop_event.is_set() and self.ws and self.ws.keep_running:
            time.sleep(self.heartbeat_interval)
            self._send({"op": 1, "d": self.seq})

    def _identify(self):
        self._send({"op": 2,"d":{"token": self.token,"intents": self.intents,"properties": {"$os": "linux","$browser": "tkinter-client","$device": "desktop"}}})

    def _resume(self):
        self._send({"op": 6,"d":{"token": self.token,"session_id": self.session_id,"seq": self.seq}})

    def _on_message(self, ws, message):
        try:
            data = json.loads(message)
        except Exception:
            return
        op = data.get("op"); t = data.get("t"); s = data.get("s")
        if s is not None:
            self.seq = s
        if op == 10:
            self.heartbeat_interval = data["d"]["heartbeat_interval"]/1000.0
            if self._hb_thread is None or not self._hb_thread.is_alive():
                self._hb_thread = threading.Thread(target=self._heartbeat_loop, daemon=True); self._hb_thread.start()
            if self.session_id:
                self._resume()
            else:
                self._identify()
        elif op == 7:
            ws.close()
        elif op == 9:
            resumable = bool(data.get("d")); time.sleep(random.uniform(1,3))
            if resumable and self.session_id:
                self._resume()
            else:
                self.session_id = None; self._identify()
        if t == "READY":
            user = data["d"]["user"]; self.session_id = data["d"]["session_id"]
            self.ui["set_status"]("Conectado"); self.ui["on_ready"](f"{user['username']}#{user.get('discriminator','0')}")

    def _on_error(self, ws, error):
        self.ui["log"](f"[error] {error}")

    def _on_close(self, ws, code, reason):
        self.ui["set_status"]("Desconectado"); self.ui["on_disconnected"]()

    def _on_open(self, ws):
        self.ui["set_status"]("Conectando…")

    def connect(self, auto_reconnect=True):
        self._auto_reconnect = auto_reconnect; self._stop_event.clear()
        def _runner():
            backoff = 1
            while not self._stop_event.is_set():
                self.ws = websocket.WebSocketApp(GATEWAY_URL,on_message=self._on_message,on_error=self._on_error,on_close=self._on_close)
                self.ws.on_open = self._on_open; self.ws.run_forever()
                if not self._auto_reconnect or self._stop_event.is_set():
                    break
                time.sleep(backoff); backoff = min(backoff*2,60)
        self._ws_thread = threading.Thread(target=_runner, daemon=True); self._ws_thread.start()

    def disconnect(self):
        self._stop_event.set()
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ui["set_status"]("Desconectado")


def change_status(token, message, emoji_id, new_status, emoji_name=None):
    headers = {"authorization": token}
    payload = {"custom_status": {"text": message}}
    if new_status:
        payload["status"] = new_status
    if emoji_id:
        payload["custom_status"]["emoji_id"] = emoji_id
        payload["custom_status"]["emoji_name"] = emoji_name or DEFAULT_EMOJI_NAME
    try:
        r = requests.patch(API_URL, headers=headers, json=payload, timeout=10)
        ok = (r.status_code == 200) or (r.status_code == 204)
        return ok, f"HTTP {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return False, f"[API error] {e}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Discord Status Rotator")
        self.geometry("800x600")
        self._rot_thread = None
        self._rot_stop = threading.Event()
        self._rot_running = False
        self._emoji_cache_frames = {}
        self._anim_tasks = {}
        self._anim_index = {}
        self._style_setup()
        self._build_ui()

    def _style_setup(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", padding=3, font=("Segoe UI", 9))
        style.configure("TLabel", padding=2, font=("Segoe UI", 9))
        style.configure("TEntry", padding=2)
        style.configure("TLabelframe", padding=4)
        style.configure("Treeview", rowheight=28)

    def _build_ui(self):
        root = ttk.Frame(self, padding=4)
        root.pack(fill=tk.BOTH, expand=True)

        top = ttk.LabelFrame(root, text="Code By Kayy")
        top.pack(fill=tk.X)
        ttk.Label(top, text="Token:").grid(row=0, column=0, sticky="w", padx=4)
        self.api_token_var = tk.StringVar()
        self.api_token_entry = ttk.Entry(top, textvariable=self.api_token_var, show="•")
        self.api_token_entry.grid(row=0, column=1, sticky="ew", padx=4)
        self.show_token = tk.BooleanVar(value=False)
        self.btn_show_token = ttk.Checkbutton(top, text="Ver", variable=self.show_token, command=self._toggle_token)
        self.btn_show_token.grid(row=0, column=2, padx=4)
        top.columnconfigure(1, weight=1)

        states = ttk.LabelFrame(root, text="Estados")
        states.pack(fill=tk.BOTH, expand=True, pady=(6, 0))

        form = ttk.Frame(states)
        form.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(form, text="Texto:").grid(row=0, column=0, sticky="w")
        self.txt_texto = tk.StringVar()
        self.entry_texto = ttk.Entry(form, textvariable=self.txt_texto)
        self.entry_texto.grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Label(form, text="Emoji ID:").grid(row=0, column=2, sticky="w")
        self.txt_emoji = tk.StringVar()
        self.entry_emoji = ttk.Entry(form, textvariable=self.txt_emoji, width=14)
        self.entry_emoji.grid(row=0, column=3, sticky="w", padx=4)
        ttk.Label(form, text="Delay:").grid(row=0, column=4, sticky="w")
        self.txt_delay = tk.StringVar(value="15")
        self.entry_delay = ttk.Entry(form, textvariable=self.txt_delay, width=6)
        self.entry_delay.grid(row=0, column=5, sticky="w", padx=4)
        ttk.Label(form, text="Estado:").grid(row=0, column=6, sticky="w")
        self.cmb_status = ttk.Combobox(form, values=["online","idle","dnd","invisible"], state="readonly", width=8)
        self.cmb_status.set("online")
        self.cmb_status.grid(row=0, column=7, sticky="w", padx=4)
        self.btn_add = ttk.Button(form, text="Añadir", command=self.add_state)
        self.btn_add.grid(row=0, column=8, padx=4)
        form.columnconfigure(1, weight=1)

        columns = ("emoji", "texto", "delay", "status")
        self.tree = ttk.Treeview(states, columns=columns, show="tree headings", height=8)
        self.tree.heading("#0", text="Icono"); self.tree.column("#0", width=40, anchor="center", stretch=False)
        self.tree.heading("emoji", text="Emoji ID"); self.tree.column("emoji", width=150, anchor="w")
        self.tree.heading("texto", text="Texto"); self.tree.column("texto", width=340, anchor="w")
        self.tree.heading("delay", text="Delay"); self.tree.column("delay", width=70, anchor="center")
        self.tree.heading("status", text="Estado"); self.tree.column("status", width=90, anchor="center")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0,4))

        actions = ttk.Frame(states)
        actions.pack(fill=tk.X, padx=4, pady=(0,4))
        self.btn_delete = ttk.Button(actions, text="Eliminar", command=self.del_selected)
        self.btn_delete.pack(side=tk.LEFT)
        self.btn_up = ttk.Button(actions, text="↑", command=lambda: self.move_selected(-1))
        self.btn_up.pack(side=tk.LEFT, padx=4)
        self.btn_down = ttk.Button(actions, text="↓", command=lambda: self.move_selected(1))
        self.btn_down.pack(side=tk.LEFT)
        self.btn_export = ttk.Button(actions, text="Exportar", command=self.export_states)
        self.btn_export.pack(side=tk.RIGHT, padx=4)
        self.btn_import = ttk.Button(actions, text="Importar", command=self.import_states)
        self.btn_import.pack(side=tk.RIGHT)

        rot = ttk.LabelFrame(root, text="Rotación")
        rot.pack(fill=tk.X, pady=(6,0))
        self.rot_status_var = tk.StringVar(value="Detenida")
        self.btn_start = ttk.Button(rot, text="Iniciar", command=self.start_rotation)
        self.btn_start.pack(side=tk.LEFT, padx=4, pady=4)
        self.btn_stop = ttk.Button(rot, text="Detener", command=self.stop_rotation)
        self.btn_stop.pack(side=tk.LEFT, padx=4)
        ttk.Label(rot, text="Estado:").pack(side=tk.LEFT, padx=(10,4))
        ttk.Label(rot, textvariable=self.rot_status_var, foreground="green").pack(side=tk.LEFT)

        gw = ttk.LabelFrame(root, text="Log")
        gw.pack(fill=tk.BOTH, expand=True, pady=(6,0))
        self.log_text = ScrolledText(gw, height=5, state="disabled", font=("Consolas", 8))
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

    def _toggle_token(self):
        self.api_token_entry.config(show="" if self.show_token.get() else "•")

    def _load_emoji_frames(self, emoji_id):
        if emoji_id in self._emoji_cache_frames:
            return self._emoji_cache_frames[emoji_id]
        frames=[]; delays=[]; animated=False
        gif_url=f"https://cdn.discordapp.com/emojis/{emoji_id}.gif?size=96&quality=lossless"
        try:
            r=requests.get(gif_url,timeout=8)
            if r.status_code==200 and r.content:
                im=Image.open(BytesIO(r.content)); n=getattr(im,"n_frames",1)
                for frame in ImageSequence.Iterator(im):
                    fr=frame.convert("RGBA").resize((EMOJI_ICON_SIZE,EMOJI_ICON_SIZE),Image.LANCZOS)
                    frames.append(ImageTk.PhotoImage(fr))
                    delays.append(frame.info.get("duration",80))
                animated=(n>1)
        except Exception:
            pass
        if not frames:
            url=f"https://cdn.discordapp.com/emojis/{emoji_id}.webp?size=96&animated=true"
            try:
                r=requests.get(url,timeout=8)
                if r.status_code==200:
                    im=Image.open(BytesIO(r.content)).convert("RGBA")
                    fr=im.resize((EMOJI_ICON_SIZE,EMOJI_ICON_SIZE),Image.LANCZOS)
                    frames=[ImageTk.PhotoImage(fr)]; delays=[1000]; animated=False
            except Exception:
                pass
        if not frames:
            im=Image.new("RGBA",(EMOJI_ICON_SIZE,EMOJI_ICON_SIZE),(230,230,230,255))
            frames=[ImageTk.PhotoImage(im)]; delays=[1000]; animated=False
        data={"frames":frames,"delays":delays,"animated":animated}
        self._emoji_cache_frames[emoji_id]=data
        return data

    def _start_item_animation(self,iid,emoji_id):
        data=self._emoji_cache_frames.get(emoji_id)
        if not data or not data["animated"]:
            return
        self._anim_index[iid]=0
        def _tick():
            if iid not in self._anim_index:
                return
            idx=self._anim_index[iid]; frames=data["frames"]; delays=data["delays"]
            self.tree.item(iid,image=frames[idx]); idx=(idx+1)%len(frames)
            self._anim_index[iid]=idx
            self._anim_tasks[iid]=self.after(delays[idx-1],_tick)
        _tick()

    def _stop_item_animation(self,iid):
        aid=self._anim_tasks.pop(iid,None)
        if aid:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        self._anim_index.pop(iid,None)

    def add_state(self):
        texto=self.txt_texto.get().strip(); delay_s=self.txt_delay.get().strip()
        emoji=self.txt_emoji.get().strip(); status=self.cmb_status.get()
        if not texto:
            messagebox.showwarning("Error","Falta texto"); return
        try:
            delay=int(delay_s) if delay_s else 15
        except ValueError:
            messagebox.showwarning("Error","Delay inválido"); return
        iid=self.tree.insert("",tk.END,text="",values=(emoji,texto,str(delay),status))
        if emoji:
            data=self._load_emoji_frames(emoji)
            self.tree.item(iid,image=data["frames"][0])
            if data["animated"]:
                self._start_item_animation(iid,emoji)
        self.txt_texto.set(""); self.txt_delay.set("15"); self.txt_emoji.set(""); self.cmb_status.set("online")

    def del_selected(self):
        for iid in self.tree.selection():
            self._stop_item_animation(iid)
            self.tree.delete(iid)

    def move_selected(self,direction):
        sel=self.tree.selection()
        if not sel:
            return
        iid=sel[0]; idx=self.tree.index(iid); new_idx=idx+direction
        if new_idx<0 or new_idx>=len(self.tree.get_children()):
            return
        self.tree.move(iid,"",new_idx)

    def _set_controls_enabled(self, enabled: bool):
        state = (tk.NORMAL if enabled else tk.DISABLED)
        for w in [
            self.api_token_entry, self.entry_texto, self.entry_emoji,
            self.entry_delay, self.cmb_status, self.btn_add,
            self.btn_delete, self.btn_up, self.btn_down,
            self.btn_export, self.btn_import, self.btn_show_token
        ]:
            try:
                w.config(state=state)
            except Exception:
                pass
        if enabled:
            self.btn_start.config(state=tk.NORMAL)
            self.btn_stop.config(state=tk.NORMAL)
        else:
            self.btn_start.config(state=tk.DISABLED)
            self.btn_stop.config(state=tk.NORMAL)

    def export_states(self):
        items = []
        for iid in self.tree.get_children():
            emoji, texto, delay, status = self.tree.item(iid, "values")
            items.append({"emoji": emoji, "texto": texto, "delay": int(delay), "status": status})
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON","*.json")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("Exportado", "Estados guardados correctamente.")
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo exportar:\n{e}")

    def import_states(self):
        path = filedialog.askopenfilename(filetypes=[("JSON","*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                items = json.load(f)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo leer el archivo:\n{e}")
            return
        for iid in self.tree.get_children():
            self._stop_item_animation(iid)
            self.tree.delete(iid)
        for it in items:
            emoji = it.get("emoji","")
            texto = it.get("texto","")
            delay = str(it.get("delay",15))
            status = it.get("status","online")
            iid = self.tree.insert("", tk.END, text="", values=(emoji, texto, delay, status))
            if emoji:
                data = self._load_emoji_frames(emoji)
                self.tree.item(iid, image=data["frames"][0])
                if data["animated"]:
                    self._start_item_animation(iid, emoji)

    def start_rotation(self):
        if self._rot_running:
            return
        if not self.api_token_var.get().strip():
            messagebox.showerror("Error","Falta token"); return
        if not self.tree.get_children():
            messagebox.showwarning("Error","Sin estados"); return
        self._rot_stop.clear(); self._rot_running=True; self.rot_status_var.set("En marcha")
        self._set_controls_enabled(False)
        def _runner():
            idx=0
            while not self._rot_stop.is_set():
                items=list(self.tree.get_children())
                if not items:
                    break
                if idx>=len(items):
                    idx=0
                values=self.tree.item(items[idx],"values")
                emoji_id,text,delay_str,status=values
                ok,info=change_status(self.api_token_var.get().strip(),text,emoji_id or None,status,None)
                self.log_text.configure(state="normal")
                self.log_text.insert(tk.END,f"[rot] {text} -> {info}\n")
                self.log_text.configure(state="disabled")
                try:
                    delay=int(delay_str)
                except Exception:
                    delay=15
                for _ in range(delay):
                    if self._rot_stop.is_set():
                        break
                    time.sleep(1)
                idx+=1
            self._rot_running=False; self.rot_status_var.set("Detenida")
            self._set_controls_enabled(True)
        self._rot_thread=threading.Thread(target=_runner,daemon=True); self._rot_thread.start()

    def stop_rotation(self):
        if not self._rot_running:
            return
        self._rot_stop.set()

    def on_close(self):
        for iid in list(self._anim_tasks.keys()):
            self._stop_item_animation(iid)
        self.stop_rotation(); self.destroy()


if __name__=="__main__":
    app=App(); app.protocol("WM_DELETE_WINDOW",app.on_close); app.mainloop()
