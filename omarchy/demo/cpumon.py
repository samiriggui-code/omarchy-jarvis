"""Relevé processeur toutes les 5 s pendant une démo : charge, température, plus gros consommateurs."""
import sys
import time

import psutil

out = open(sys.argv[1], "w", buffering=1)
psutil.cpu_percent(percpu=True)
for p in psutil.process_iter():
    try:
        p.cpu_percent()
    except psutil.Error:
        pass
while True:
    time.sleep(5)
    cores = psutil.cpu_percent(percpu=True)
    temps = psutil.sensors_temperatures().get("coretemp") or []
    t = max((s.current for s in temps), default=0)
    procs = []
    for p in psutil.process_iter(["name"]):
        try:
            procs.append((p.cpu_percent(), p.info["name"]))
        except psutil.Error:
            pass
    top = sorted(procs, reverse=True)[:4]
    out.write(f"{time.strftime('%H:%M:%S')} cpu={sum(cores) / len(cores):5.1f}% temp={t:.0f}°C "
              f"load={psutil.getloadavg()[0]:.2f} top=" + ", ".join(f"{n}:{c:.0f}" for c, n in top) + "\n")
