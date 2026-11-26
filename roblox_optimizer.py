import os
import re
import glob
import json
import shutil
import subprocess
import winreg
import tkinter as tk
from tkinter import ttk, messagebox

APP_DIR = os.path.join(os.environ["APPDATA"], "RobloxOptimizer")
STATE_FILE = os.path.join(APP_DIR, "estado_original.json")
BACKUP_FILE = os.path.join(APP_DIR, "GlobalBasicSettings_backup.xml")
ROBLOX_DIR = os.path.join(os.environ["LOCALAPPDATA"], "Roblox")
ROBLOX_PROCESS = "RobloxPlayerBeta.exe"
os.makedirs(APP_DIR, exist_ok=True)

HKCU = winreg.HKEY_CURRENT_USER
GAMEBAR_KEY = r"Software\Microsoft\GameBar"
PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
VISUALFX_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects"
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
GUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
QUALITY_RE = re.compile(r'(<int name="GraphicsQualityLevel">)(\d+)(</int>)')


# ---------- utilidades ----------
def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return r.returncode == 0, r.stdout.strip()


def reg_get(path, name, default=None):
    try:
        with winreg.OpenKey(HKCU, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def reg_set(path, name, value):
    with winreg.CreateKey(HKCU, path) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)


def is_roblox_running():
    _, out = run(["tasklist", "/FI", f"IMAGENAME eq {ROBLOX_PROCESS}"])
    return ROBLOX_PROCESS.lower() in out.lower()


# ---------- plano de energia ----------
def get_active_scheme():
    _, out = run(["powercfg", "/getactivescheme"])
    m = GUID_RE.search(out)
    return m.group(0) if m else None


def set_high_performance():
    ok, _ = run(["powercfg", "/setactive", HIGH_PERF_GUID])
    if ok:
        return True
    # Em alguns notebooks o plano não existe; cria a partir do padrão
    _, out = run(["powercfg", "/duplicatescheme", HIGH_PERF_GUID])
    m = GUID_RE.search(out)
    if m:
        ok, _ = run(["powercfg", "/setactive", m.group(0)])
        return ok
    return False


# ---------- configurações do Roblox ----------
def find_roblox_settings():
    files = glob.glob(os.path.join(ROBLOX_DIR, "GlobalBasicSettings_*.xml"))
    return max(files, key=os.path.getmtime) if files else None


def get_quality(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        m = QUALITY_RE.search(f.read())
    return int(m.group(2)) if m else None


def set_quality(path, level):
    with open(path, encoding="utf-8", errors="ignore") as f:
        text = f.read()
    new, n = QUALITY_RE.subn(rf"\g<1>{level}\g<3>", text)
    if n == 0:
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    return True


# ---------- prioridade e limpeza ----------
def set_roblox_priority():
    cmd = ("Get-Process RobloxPlayerBeta -ErrorAction SilentlyContinue | "
           "ForEach-Object { $_.PriorityClass = 'High' }")
    run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd])


def clean_temp():
    freed = 0
    folders = {os.environ.get("TEMP", ""), r"C:\Windows\Temp"}
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        for root, dirs, files in os.walk(folder, topdown=False):
            for name in files:
                p = os.path.join(root, name)
                try:
                    size = os.path.getsize(p)
                    os.remove(p)
                    freed += size
                except OSError:
                    pass  # arquivo em uso, ignora
            for name in dirs:
                try:
                    os.rmdir(os.path.join(root, name))
                except OSError:
                    pass
    return freed


# ---------- estado (para restaurar) ----------
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return None


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def capture_original_state():
    state = load_state()
    if state:
        return state  # já guardado: não sobrescreve os valores originais
    settings_path = find_roblox_settings()
    state = {
        "power": get_active_scheme(),
        "game_mode": reg_get(GAMEBAR_KEY, "AutoGameModeEnabled", 1),
        "transparency": reg_get(PERSONALIZE_KEY, "EnableTransparency", 1),
        "visualfx": reg_get(VISUALFX_KEY, "VisualFXSetting", 0),
        "settings_file": settings_path,
        "quality": get_quality(settings_path) if settings_path else None,
    }
    if settings_path:
        shutil.copy(settings_path, BACKUP_FILE)
    save_state(state)
    return state


# ---------- ações ----------
def apply_optimizations(opts, quality, log):
    capture_original_state()

    if opts["power"]:
        ok = set_high_performance()
        log("Plano de energia: alto desempenho" if ok else "Plano de energia: não foi possível alterar")
    if opts["game_mode"]:
        reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", 1)
        log("Modo de Jogo ativado")
    if opts["transparency"]:
        reg_set(PERSONALIZE_KEY, "EnableTransparency", 0)
        log("Transparências desativadas (reinicie o Explorer ou faça logoff para ver)")
    if opts["visualfx"]:
        reg_set(VISUALFX_KEY, "VisualFXSetting", 2)  # 2 = ajustar para melhor desempenho
        log("Efeitos visuais: modo desempenho")
    if opts["temp"]:
        freed = clean_temp()
        log(f"Arquivos temporários removidos: {freed / (1024 * 1024):.1f} MB liberados")

    if quality is not None:
        if is_roblox_running():
            log("Qualidade do Roblox NÃO alterada: feche o Roblox e aplique novamente")
        else:
            path = find_roblox_settings()
            if path and set_quality(path, quality):
                log(f"Qualidade gráfica do Roblox definida para {quality}")
            else:
                log("Não encontrei o arquivo de configurações do Roblox. Abra o Roblox uma vez e feche.")

    if opts["priority"]:
        if is_roblox_running():
            set_roblox_priority()
            log("Prioridade do Roblox definida como alta")
        else:
            log("Prioridade: o Roblox não está aberto. Abra o jogo e clique em aplicar de novo")

    log("Concluído.")


def restore_original(log):
    state = load_state()
    if not state:
        log("Nenhum estado salvo. Nada para restaurar.")
        return
    if state.get("power"):
        run(["powercfg", "/setactive", state["power"]])
        log("Plano de energia restaurado")
    reg_set(GAMEBAR_KEY, "AutoGameModeEnabled", state.get("game_mode", 1))
    reg_set(PERSONALIZE_KEY, "EnableTransparency", state.get("transparency", 1))
    reg_set(VISUALFX_KEY, "VisualFXSetting", state.get("visualfx", 0))
    log("Modo de Jogo, transparências e efeitos visuais restaurados")
    if state.get("settings_file") and state.get("quality") is not None:
        if is_roblox_running():
            log("Feche o Roblox para restaurar a qualidade gráfica original")
        elif os.path.exists(state["settings_file"]):
            set_quality(state["settings_file"], state["quality"])
            log(f"Qualidade gráfica do Roblox restaurada para {state['quality']}")
    os.remove(STATE_FILE)
    log("Estado original apagado. Limpeza concluída.")


# ---------- interface ----------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Roblox Optimizer")
        self.geometry("560x640")
        self.resizable(False, False)

        self.vars = {
            "power": tk.BooleanVar(value=True),
            "game_mode": tk.BooleanVar(value=True),
            "transparency": tk.BooleanVar(value=True),
            "visualfx": tk.BooleanVar(value=True),
            "temp": tk.BooleanVar(value=True),
            "priority": tk.BooleanVar(value=True),
        }
        self.quality = tk.StringVar(value="Não alterar")

        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Otimizador para Roblox", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Escolha o que aplicar. Tudo pode ser desfeito.").pack(anchor="w", pady=(0, 12))

        options = [
            ("power", "Plano de energia de alto desempenho"),
            ("game_mode", "Ativar Modo de Jogo do Windows"),
            ("transparency", "Desativar efeitos de transparência"),
            ("visualfx", "Efeitos visuais do Windows em modo desempenho"),
            ("temp", "Limpar arquivos temporários"),
            ("priority", "Prioridade alta para o processo do Roblox (com o jogo aberto)"),
        ]
        for key, text in options:
            ttk.Checkbutton(frame, text=text, variable=self.vars[key]).pack(anchor="w", pady=2)

        q_frame = ttk.Frame(frame)
        q_frame.pack(anchor="w", pady=(12, 2))
        ttk.Label(q_frame, text="Qualidade gráfica do Roblox (texturas, sombras, efeitos):").pack(side="left")
        values = ["Não alterar"] + [str(i) for i in range(1, 11)]
        ttk.Combobox(q_frame, textvariable=self.quality, values=values, width=12,
                     state="readonly").pack(side="left", padx=6)
        ttk.Label(frame, text="1 = mínimo (menos texturas, mais FPS)   10 = máximo",
                  foreground="gray").pack(anchor="w")

        btns = ttk.Frame(frame)
        btns.pack(fill="x", pady=14)
        ttk.Button(btns, text="Aplicar otimizações", command=self.on_apply).pack(side="left", expand=True, fill="x", padx=4)
        ttk.Button(btns, text="Restaurar original", command=self.on_restore).pack(side="left", expand=True, fill="x", padx=4)

        ttk.Label(frame, text="Registro:").pack(anchor="w")
        self.log_box = tk.Text(frame, height=14, state="disabled", wrap="word")
        self.log_box.pack(fill="both", expand=True)

    def log(self, msg):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.update_idletasks()

    def on_apply(self):
        opts = {k: v.get() for k, v in self.vars.items()}
        q = self.quality.get()
        quality = None if q == "Não alterar" else int(q)
        try:
            apply_optimizations(opts, quality, self.log)
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def on_restore(self):
        if messagebox.askyesno("Restaurar", "Voltar as configurações ao estado original?"):
            try:
                restore_original(self.log)
            except Exception as e:
                messagebox.showerror("Erro", str(e))


if __name__ == "__main__":
    App().mainloop()
