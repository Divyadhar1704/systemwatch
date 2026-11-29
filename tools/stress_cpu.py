"""Generate real CPU load for demonstrating SystemWatch alerts.

Usage:
    python tools/stress_cpu.py                 # all cores, 30 seconds
    python tools/stress_cpu.py --seconds 60 --workers 4

Press Ctrl+C to stop early.
"""
import argparse
import multiprocessing as mp
import time


def burn(stop_at: float):
    x = 0
    while time.time() < stop_at:
        x = (x * 31 + 7) % 1_000_003


def main():
    parser = argparse.ArgumentParser(description="Burn CPU to trigger SystemWatch alerts")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--workers", type=int, default=mp.cpu_count())
    args = parser.parse_args()

    stop_at = time.time() + args.seconds
    print(f"Loading {args.workers} worker(s) for {args.seconds}s - watch the dashboard...")
    procs = [mp.Process(target=burn, args=(stop_at,)) for _ in range(args.workers)]
    for p in procs:
        p.start()
    try:
        for p in procs:
            p.join()
    except KeyboardInterrupt:
        for p in procs:
            p.terminate()
    print("Done.")


if __name__ == "__main__":   # required on Windows: child processes re-import this module
    main()
