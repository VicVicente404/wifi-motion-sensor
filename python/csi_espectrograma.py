#!/usr/bin/env python3
"""
CSI ao vivo com ESP32 (Vespa): espectrograma de movimento.

Linhas esperadas na serial (geradas pelo firmware do receptor):
    CSI,seq,timestamp_us,rssi,descartados,amp0,amp1,...,amp63
Linhas que comecam com '#' sao ignoradas (status).

Uso:
    python csi_espectrograma.py --porta COM10          # ao vivo
    python csi_espectrograma.py --demo                 # sem hardware (simulado)
    python csi_espectrograma.py --porta COM10 --salvar gravacao.csv

Teclas na janela:
    C = calibrar (faca isso com o ambiente PARADO, ninguem se mexendo)
    R = remover calibracao (volta ao modo automatico)

IMPORTANTE: feche o Monitor Serial do Arduino IDE antes (so um programa
pode usar a porta por vez).
"""
import argparse
import collections
import threading
import time

import numpy as np
from scipy.signal import butter, sosfiltfilt, spectrogram
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

# ---------------- Parametros ----------------
BAUD = 1_000_000
FS = 100.0            # taxa de reamostragem (Hz) - igual a taxa do AP
WIN = 8.0             # janela mostrada (segundos)
FMAX = 30.0           # frequencia maxima exibida (Hz)
HP_HZ = 0.5           # passa-alta: remove variacao lenta (deriva)
NPERSEG = 64          # janela da FFT (0,64 s)
NOVERLAP = 60         # sobreposicao (passo de 40 ms)
NFFT = 128            # zero-padding para a imagem ficar suave
BANDA = (1.0, 25.0)   # banda usada no indice de movimento (Hz)
LIMIAR = 3.0          # movimento = indice > LIMIAR x baseline
N_AMPS = 64
SOS = butter(2, HP_HZ / (FS / 2), btype="highpass", output="sos")


# ---------------- Armazenamento e pre-processamento ----------------
class Fluxo:
    """Recebe pacotes CSI, limpa e guarda numa janela deslizante."""

    def __init__(self):
        self.lock = threading.Lock()
        self.dados = collections.deque(maxlen=4000)   # (t_seg, rssi, vetor)
        self.mask = None                              # subportadoras uteis
        self.calib = []
        self.medias = collections.deque(maxlen=50)
        self.prev_ts = None
        self.t_us = 0
        self.outliers = 0

    def adicionar(self, ts_raw, rssi, amps):
        ts = ts_raw & 0xFFFFFFFF                      # trata timestamp negativo/overflow
        if self.prev_ts is None:
            dt = 0
        else:
            dt = (ts - self.prev_ts) & 0xFFFFFFFF
        self.prev_ts = ts
        if dt > 2_000_000:                            # buraco > 2 s: recomeça
            with self.lock:
                self.dados.clear()
            dt = 0
        self.t_us += dt

        # 1) descobre sozinho quais colunas sao uteis (ignora cabecalho, DC e guard bands)
        if self.mask is None:
            self.calib.append(amps)
            if len(self.calib) >= 100:
                med = np.median(np.vstack(self.calib), axis=0)
                m = (med >= 1) & (np.arange(N_AMPS) >= 6)
                if m.sum() < 20:                      # fallback
                    m = np.zeros(N_AMPS, bool)
                    m[6:59] = True
                    m[32] = False
                self.mask = m
                print(f"[info] {m.sum()} subportadoras uteis")
            return

        v = amps[self.mask].astype(float)
        media = v.mean()
        if media <= 0:
            return

        # 2) descarta quadros "estranhos" (beacon, ganho diferente...)
        if len(self.medias) >= 20:
            ref = np.median(self.medias)
            if media < 0.5 * ref or media > 2.0 * ref:
                self.outliers += 1
                return
        self.medias.append(media)

        # 3) normaliza por pacote (remove saltos de ganho)
        v /= media
        with self.lock:
            self.dados.append((self.t_us / 1e6, float(rssi), v))

    def calcula(self):
        """Reamostra a janela em FS fixo e calcula o espectrograma."""
        with self.lock:
            arr = list(self.dados)
        if len(arr) < 50:
            return None
        t = np.array([a[0] for a in arr])
        rssi = np.array([a[1] for a in arr])
        X = np.vstack([a[2] for a in arr])
        t_fim = t[-1]
        if t_fim - t[0] < WIN:
            return {"coletando": (t_fim - t[0]) / WIN}

        n = int(WIN * FS)
        grade = t_fim - (n - 1 - np.arange(n)) / FS
        Xg = np.empty((n, X.shape[1]))
        for j in range(X.shape[1]):
            Xg[:, j] = np.interp(grade, t, X[:, j])
        Y = sosfiltfilt(SOS, Xg, axis=0)              # sem DC / deriva lenta

        f, ts, S = spectrogram(Y.T, fs=FS, window="hann", nperseg=NPERSEG,
                               noverlap=NOVERLAP, nfft=NFFT, detrend=False,
                               scaling="density", mode="psd")
        S = S.mean(axis=0)                            # media entre subportadoras
        sel = f <= FMAX
        banda = (f >= BANDA[0]) & (f <= BANDA[1])
        sel_r = t >= t_fim - WIN
        return {
            "f": f[sel],
            "ts": ts - WIN,
            "S_db": 10 * np.log10(S[sel] + 1e-12),
            "idx": S[banda].mean(axis=0),
            "Y": Y,
            "t_rssi": t[sel_r] - t_fim,
            "rssi": rssi[sel_r],
            "pps": int(np.sum(t > t_fim - 1.0)),
        }


# ---------------- Fontes de dados ----------------
def le_serial(porta, fluxo, parar, arquivo):
    import serial
    ser = serial.Serial(porta, BAUD, timeout=0.2)
    print(f"[info] porta {porta} aberta a {BAUD}. "
          "Se a placa reiniciar, aguarde ~10 s ate ela conectar no AP.")
    fout = open(arquivo, "w") if arquivo else None
    while not parar.is_set():
        try:
            linha = ser.readline().decode("ascii", "ignore").strip()
        except Exception as e:
            print("[erro serial]", e)
            time.sleep(0.5)
            continue
        if not linha:
            continue
        if linha.startswith("#"):
            if not linha.startswith("# wifi="):
                print(linha)
            continue
        if not linha.startswith("CSI,"):
            continue
        p = linha.split(",")
        try:
            vals = np.array(p[5:], dtype=int)
            if len(vals) != N_AMPS:                   # linha cortada
                continue
            ts, rssi = int(p[2]), int(p[3])
        except ValueError:
            continue
        if fout:
            fout.write(linha + "\n")
        fluxo.adicionar(ts, rssi, vals)
    ser.close()
    if fout:
        fout.close()


def simula(fluxo, parar):
    """Gera dados falsos: 6 s parado, 8 s 'andando' (Doppler), repete a cada 20 s."""
    rng = np.random.default_rng(1)
    k = np.arange(N_AMPS)
    base = 15 + 3 * np.sin(k / 9.0)
    t_us, fase = 0, 0.0
    ini = time.time()
    while not parar.is_set():
        dt = 10000 + int(rng.integers(-300, 300))
        if rng.random() < 0.05:
            dt += 10000                               # pacote perdido no ar
        t_us += dt
        t = t_us / 1e6
        ciclo = t % 20
        amp = base * (1 + 0.01 * np.sin(2 * np.pi * 0.3 * t))     # respiracao fraca
        if 6 <= ciclo < 14:
            f = 8 + 5 * np.sin(2 * np.pi * ciclo / 8)             # velocidade variando
            fase += 2 * np.pi * f * dt / 1e6
            amp = amp * (1 + 0.25 * np.sin(fase + k * 0.25))
        amp = amp + rng.normal(0, 0.15, N_AMPS)
        amp[:6] = 0
        amp[-5:] = 0
        amp[32] = 0
        amp[0], amp[1] = 91, 4
        ts_raw = (t_us + 4_294_960_000) & 0xFFFFFFFF  # cruza o overflow de proposito
        fluxo.adicionar(ts_raw, -60 + int(rng.integers(-2, 3)), np.rint(amp).astype(int))
        espera = ini + t - time.time()
        if espera > 0:
            time.sleep(espera)


# ---------------- Painel visual ----------------
class Painel:
    def __init__(self, fluxo):
        self.fluxo = fluxo
        self.baseline = None
        self.idx_atual = None
        self.lo = self.hi = self.vh = None

        self.fig = plt.figure(figsize=(12, 8.5))
        try:
            self.fig.canvas.manager.set_window_title("CSI - espectrograma de movimento")
        except Exception:
            pass
        gs = self.fig.add_gridspec(3, 1, height_ratios=[3, 2, 1.6], hspace=0.45)
        self.ax1 = self.fig.add_subplot(gs[0])
        self.ax2 = self.fig.add_subplot(gs[1])
        self.ax3 = self.fig.add_subplot(gs[2])
        self.ax3b = self.ax3.twinx()

        self.im1 = self.ax1.imshow(np.zeros((4, 4)), aspect="auto", origin="lower",
                                   cmap="turbo", extent=[-WIN, 0, 0, FMAX])
        self.ax1.set_ylabel("Frequencia Doppler (Hz)")
        self.ax1.set_xlabel("segundos atras")
        self.fig.colorbar(self.im1, ax=self.ax1, pad=0.01, label="dB")
        self.txt = self.ax1.text(0.5, 0.5, "", transform=self.ax1.transAxes, ha="center",
                                 va="center", fontsize=16, color="white",
                                 bbox=dict(facecolor="black", alpha=0.6))

        self.im2 = self.ax2.imshow(np.zeros((4, 4)), aspect="auto", origin="lower",
                                   cmap="coolwarm", extent=[-WIN, 0, 0, 52])
        self.ax2.set_ylabel("Subportadora")
        self.ax2.set_xlabel("segundos atras")
        self.ax2.set_title("Variacao do sinal por subportadora", fontsize=9)

        self.lm, = self.ax3.plot([], [], color="tab:red", lw=2, label="Indice de movimento")
        self.ax3.axhline(LIMIAR, color="k", ls="--", lw=1)
        self.ax3.set_xlim(-WIN, 0)
        self.ax3.set_ylabel("Movimento (x baseline)", color="tab:red")
        self.ax3.set_xlabel("segundos atras")
        self.lr, = self.ax3b.plot([], [], color="gray", lw=1)
        self.ax3b.set_ylabel("RSSI (dBm)", color="gray")

        self.fig.canvas.mpl_connect("key_press_event", self.tecla)
        self.anim = FuncAnimation(self.fig, self.atualiza, interval=100,
                                  cache_frame_data=False)

    def tecla(self, ev):
        if ev.key in ("c", "C") and self.idx_atual is not None:
            self.baseline = float(np.median(self.idx_atual))
            print("[info] calibrado (ambiente parado = baseline).")
        elif ev.key in ("r", "R"):
            self.baseline = None
            print("[info] calibracao removida (modo automatico).")

    def atualiza(self, _):
        r = self.fluxo.calcula()
        if r is None:
            self.txt.set_text("Aguardando pacotes CSI...")
            return
        if "coletando" in r:
            self.txt.set_text(f"Coletando janela... {100 * r['coletando']:.0f}%")
            return
        self.txt.set_text("")

        # --- espectrograma ---
        S = r["S_db"]
        lo, hi = np.percentile(S, 5), np.percentile(S, 99.5)
        hi = max(hi, lo + 15)
        self.lo = lo if self.lo is None else 0.8 * self.lo + 0.2 * lo
        self.hi = hi if self.hi is None else 0.8 * self.hi + 0.2 * hi
        self.im1.set_data(S)
        self.im1.set_extent([r["ts"][0], r["ts"][-1], 0, r["f"][-1]])
        self.im1.set_clim(self.lo, self.hi)

        # --- mapa por subportadora ---
        Y = r["Y"]
        s = 3 * float(np.std(Y)) + 1e-9
        self.vh = s if self.vh is None else 0.8 * self.vh + 0.2 * s
        self.im2.set_data(Y.T)
        self.im2.set_extent([-WIN, 0, 0, Y.shape[1]])
        self.im2.set_clim(-self.vh, self.vh)

        # --- indice de movimento ---
        idx = r["idx"]
        self.idx_atual = idx
        base = self.baseline if self.baseline else max(np.percentile(idx, 10), 1e-12)
        razao = idx / base
        self.lm.set_data(r["ts"], razao)
        self.ax3.set_ylim(0, max(2 * LIMIAR, 1.2 * razao.max()))
        self.lr.set_data(r["t_rssi"], r["rssi"])
        self.ax3b.set_xlim(-WIN, 0)
        self.ax3b.set_ylim(r["rssi"].min() - 3, r["rssi"].max() + 3)

        movendo = razao[-12:].mean() > LIMIAR
        modo = "calibrado" if self.baseline else "auto (aperte C com ambiente parado)"
        self.ax1.set_title(
            ("MOVIMENTO DETECTADO" if movendo else "PARADO")
            + f"  |  {r['pps']} pacotes/s  |  RSSI {r['rssi'][-1]:.0f} dBm  |  "
              f"quadros descartados: {self.fluxo.outliers}  |  {modo}",
            color="red" if movendo else "green", fontsize=11, fontweight="bold")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--porta", default="COM10", help="porta serial do receptor (RX)")
    ap.add_argument("--demo", action="store_true", help="dados simulados, sem hardware")
    ap.add_argument("--salvar", default=None, help="salva as linhas CSI cruas num arquivo")
    args = ap.parse_args()

    fluxo = Fluxo()
    parar = threading.Event()
    alvo = (lambda: simula(fluxo, parar)) if args.demo else \
           (lambda: le_serial(args.porta, fluxo, parar, args.salvar))
    th = threading.Thread(target=alvo, daemon=True)
    th.start()

    painel = Painel(fluxo)
    try:
        plt.show()
    finally:
        parar.set()


if __name__ == "__main__":
    main()
