#!/usr/bin/env python3
"""Storage plot: stored data, data in the ISL queues and mean round-trip time over time.

Reads the packet statistics (packet_stats/experiment4/packet_statisticsS<run>.txt, columns
node,time,packets in the system,packet ids,mean RTT,dropped,missing,stale) and the queue
statistics (queue_stats/experiment4/queue_statisticsS<run>.csv) of a run in chunks, so that long
runs with millions of lines fit into memory, and writes stored_queue_rtt.pdf (and .png; --name).

Data volumes are shown in bytes (packets x --packet-bytes, default 1500 bytes of payload), each
panel in the unit (kB, MB, GB, TB) that suits its values:
    stored data          data packets stored in the system (each stored as an up and a down copy)
    data in ISL queues   all packets in the ISL data queues (up, down, left, right; incl. dummies)
    mean round-trip time of the copies, averaged over all satellites

Ring switch times are taken from the console output of the run (--log std_out.txt, lines
'... FIRE ring-UP ...' / '... FIRE ring-DOWN ...'); without --log no switches are marked.
Dropped and missing packets are printed at the end.

Example:
    python3 plot_storage.py mysim_results/packet_stats/experiment4/packet_statisticsS30.txt \\
        mysim_results/queue_stats/experiment4/queue_statisticsS30.csv \\
        --log mysim_results/std_out.txt --out figures

Scaled runs (--scale k, the run's --scale): stored data, queue contents and the dropped and missing packets
are multiplied by k, so that all volumes and counts are given at 80 Gbit/s as in the paper; times and
round-trip times are unchanged.
Besides the figure, the script prints the values of section "Lossless Operation and Constant Storage" (fill time, plateau, queue level at
the start, drop at every relocation, peaks, round-trip time between relocations, share of the stored
data in the queues).

Requires numpy, pandas and matplotlib.
"""
import argparse
import os
import re
import sys

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

# style (same as the figures of the simulation results section)
SURF, INK, INK2, MUTED, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#898781', '#e6e5e1'
BLUE, ORANGE, AQUA = '#2a78d6', '#eb6834', '#1baf7a'
RTT_NONE = 10.0  # mean RTT written by a satellite before it has measured one
BYTE_UNITS = [(1e12, 'TB'), (1e9, 'GB'), (1e6, 'MB'), (1e3, 'kB'), (1.0, 'bytes')]


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('packet_file', help='packet_statisticsS<run>.txt')
    ap.add_argument('queue_file', help='queue_statisticsS<run>.csv')
    ap.add_argument('--log', help='console output of the run (std_out.txt) with the ring switch times')
    ap.add_argument('--out', default='.', help='output folder (default: current folder)')
    ap.add_argument('--name', default='stored_queue_rtt', help='file name without extension (default: stored_queue_rtt)')
    ap.add_argument('--height', type=float, default=1.8, help='figure height [in] at 3.5 in width')
    ap.add_argument('--format', nargs='+', default=['pdf', 'png'], help='output formats (default: pdf png)')
    ap.add_argument('--packet-bytes', type=float, default=1500.0,
                    help='bytes of data per packet (default 1500, the payload size)')
    ap.add_argument('--scale', type=float, default=1.0,
                    help='similarity scale k of the run: volumes are multiplied by k (default 1)')
    ap.add_argument('--bin', type=float, default=1.0, help='time resolution of the stored data [s] (default 1)')
    ap.add_argument('--smooth', type=float, default=5.0,
                    help='time resolution of the queue and RTT curves [s] (default 5)')
    ap.add_argument('--skip', type=float, default=1.0,
                    help='leave out the first seconds (initial fill) [s] (default 1)')
    ap.add_argument('--tmax', type=float, default=None, help='end of the plotted time range [s]')
    ap.add_argument('--chunksize', type=int, default=5_000_000, help='lines read at once (default 5e6)')
    return ap.parse_args()


def read_switch_times(log):
    """Ring switch times {'UP': [...], 'DOWN': [...]} from the console output of a run."""
    switches = {'UP': set(), 'DOWN': set()}
    if not log:
        return {k: [] for k in switches}
    scheduled = {'UP': set(), 'DOWN': set()}
    with open(log, errors='replace') as f:
        for line in f:
            m = re.search(r't=([0-9.]+)s\s+FIRE ring-(UP|DOWN)', line)
            if m:
                switches[m.group(2)].add(round(float(m.group(1)), 3))
                continue
            m = re.search(r'ring-(UP|DOWN) step\s*\d+:.*t\*=([0-9.]+)s', line)
            if m:
                scheduled[m.group(1)].add(round(float(m.group(2)), 3))
    if not switches['UP'] and not switches['DOWN']:
        switches = scheduled
    return {k: sorted(v) for k, v in switches.items()}


class BinSum:
    """Sums and counts of values per time bin, grown on demand."""

    def __init__(self, width):
        self.width = width
        self.sum = np.zeros(0)
        self.cnt = np.zeros(0)

    def add(self, time, value):
        b = np.floor(time / self.width).astype(np.int64)
        n = b.max() + 1
        if n > len(self.sum):
            grow = max(n, int(len(self.sum) * 1.5))
            self.sum = np.pad(self.sum, (0, grow - len(self.sum)))
            self.cnt = np.pad(self.cnt, (0, grow - len(self.cnt)))
        self.sum[:n] += np.bincount(b, weights=value, minlength=n)
        self.cnt[:n] += np.bincount(b, minlength=n)

    def mean(self, skip=0.0):
        """(bin centres, mean per bin) of the bins with data that start at or after `skip` [s]."""
        start = np.arange(len(self.sum)) * self.width
        used = (self.cnt > 0) & (start >= skip)
        return start[used] + 0.5 * self.width, self.sum[used] / self.cnt[used]


def read_packet_stats(path, args):
    stored, rtt = BinSum(args.bin), BinSum(args.smooth)
    last_dropped, last_missing = {}, {}
    nodes = set()
    names = ['node', 'time', 'stored', 'ids', 'rtt', 'dropped', 'missing', 'stale']
    rows = 0
    for chunk in pd.read_csv(path, header=None, names=names, usecols=range(8), comment='n',
                             chunksize=args.chunksize, dtype=np.float64, engine='c'):
        chunk = chunk.dropna()
        if args.tmax is not None:
            chunk = chunk[chunk['time'] <= args.tmax]
        if chunk.empty:
            continue
        rows += len(chunk)
        t = chunk['time'].to_numpy()
        nodes.update(np.unique(chunk['node'].to_numpy(np.int64)).tolist())
        stored.add(t, chunk['stored'].to_numpy())
        has_rtt = chunk['rtt'].to_numpy() != RTT_NONE
        if has_rtt.any():
            rtt.add(t[has_rtt], chunk['rtt'].to_numpy()[has_rtt])
        # dropped is cumulative per satellite, missing is the current count: keep the last line per node
        last = chunk.sort_values('time').groupby('node').last()
        for n, row in last.iterrows():
            last_dropped[n] = row['dropped']
            last_missing[n] = row['missing']
        print(f'  packet statistics: {rows:,} lines read', file=sys.stderr, end='\r')
    print(file=sys.stderr)
    return stored, rtt, len(nodes), sum(last_dropped.values()), sum(last_missing.values())


def read_queue_stats(path, args):
    queued = BinSum(args.smooth)
    nodes = set()
    rows = 0
    for chunk in pd.read_csv(path, header=None, usecols=range(6),
                             names=['node', 'time', 'up', 'down', 'left', 'right'],
                             comment='n', chunksize=args.chunksize, dtype=np.float64, engine='c'):
        chunk = chunk.dropna()
        if args.tmax is not None:
            chunk = chunk[chunk['time'] <= args.tmax]
        if chunk.empty:
            continue
        rows += len(chunk)
        nodes.update(np.unique(chunk['node'].to_numpy(np.int64)).tolist())
        queued.add(chunk['time'].to_numpy(), chunk[['up', 'down', 'left', 'right']].sum(axis=1).to_numpy())
        print(f'  queue statistics: {rows:,} lines read', file=sys.stderr, end='\r')
    print(file=sys.stderr)
    return queued, len(nodes)


def byte_unit(values):
    """(factor, name) of the largest unit in which the values of a curve reach at least 1."""
    top = float(np.nanmax(np.abs(values))) if len(values) else 0.0
    for factor, name in BYTE_UNITS:
        if top >= factor:
            return factor, name
    return 1.0, 'bytes'


def format_bytes(value):
    factor, name = byte_unit(np.array([value]))
    return f'{value / factor:.3f} {name}'


def report(ts, st, tq, qu, tr, rv, switches, args):
    """Values for the text (section "Lossless Operation and Constant Storage"), all volumes at 80 Gbit/s."""
    gb = 1e9
    plateau = np.median(st[ts > ts.max() / 2])
    full = ts[st >= 0.99 * plateau]
    print('\n--- values for the text (volumes at 80 Gbit/s, %g bytes per packet) ---' % args.packet_bytes)
    print(f'stored data plateau: {plateau / gb:.2f} GB ({plateau / args.packet_bytes / 1e6:.2f} M packets)'
          f'; reaches 99 % at {full.min():.1f} s' if len(full) else '')
    after = ts > (full.min() + 5 if len(full) else 0)
    if after.any():
        print(f'stored data after the fill: {st[after].min() / gb:.4f} .. {st[after].max() / gb:.4f} GB '
              f'(spread {100 * (st[after].max() - st[after].min()) / plateau:.3f} %)')
    sw = sorted([(t, r) for r in switches for t in switches[r]])
    t_full = full.min() if len(full) else 0
    start = (tq > t_full + 2) & (tq < t_full + 15)
    if start.any():
        print(f'queues at the start (after the fill): {np.median(qu[start]) / gb:.3f} GB')
    print('relocations: queue level in the 10 s before -> minimum in the 30 s after (drop)')
    for t, r in sw:
        b = (tq >= t - 10) & (tq < t)
        a = (tq >= t) & (tq < t + 30)
        if b.any() and a.any():
            q0, q1 = qu[b].max(), qu[a].min()
            print(f'  {r:4s} {t:8.1f} s: {q0 / gb:.3f} -> {q1 / gb:.3f} GB (drop {(q0 - q1) / gb:.3f} GB)')
    edges = [0.0] + [t for t, _ in sw] + [float(tq.max()) + 1]
    print('per interval between relocations: queue peak, mean round-trip time')
    for a, b in zip(edges[:-1], edges[1:]):
        mq = (tq >= a) & (tq < b)
        mr = (tr >= a + 5) & (tr < b - 5)
        if mq.any():
            rtt_s = f'{rv[mr].mean():.4f} s' if mr.any() else '-'
            print(f'  [{a:7.1f}, {b:7.1f}) s: queue peak {qu[mq].max() / gb:.3f} GB, mean RTT {rtt_s}')
    print(f'largest share of the stored data in the queues: {100 * qu.max() / plateau:.1f} %')


def main():
    args = parse_args()
    switches = read_switch_times(args.log)
    if args.log:
        print('ring switches:', switches)
    stored, rtt, n_pkt, dropped, missing = read_packet_stats(args.packet_file, args)
    queued, n_queue = read_queue_stats(args.queue_file, args)

    # every satellite writes one line per statistics interval: total = number of satellites x mean per line
    ts, st = stored.mean(args.skip)
    tq, qu = queued.mean(args.skip)
    tr, rv = rtt.mean(args.skip)
    if not len(ts) or not len(tq):
        sys.exit('no data after --skip')
    st = st * n_pkt * args.packet_bytes * args.scale
    qu = qu * n_queue * args.packet_bytes * args.scale
    if args.scale != 1:
        print(f'volumes scaled by k = {args.scale:g} (shown at 80 Gbit/s)')

    # paper style (same as the other figures of the evaluation): serif 7.5 pt, one column wide
    plt.rcParams.update({'font.family': 'serif', 'font.size': 7.5, 'axes.edgecolor': '#5a5955',
                         'axes.linewidth': 0.6, 'xtick.color': '#1a1a1a', 'ytick.color': '#1a1a1a',
                         'xtick.major.width': 0.6, 'ytick.major.width': 0.6, 'xtick.major.size': 2,
                         'ytick.major.size': 2, 'axes.labelcolor': '#000000', 'text.color': '#000000',
                         'figure.facecolor': 'white', 'savefig.facecolor': 'white', 'pdf.fonttype': 42})
    fig, axes = plt.subplots(3, 1, figsize=(3.5, args.height), sharex=True, layout='constrained',
                             gridspec_kw={'height_ratios': [0.6, 1.25, 0.9]})
    fig.get_layout_engine().set(h_pad=0.01, hspace=0.04)
    for ax in axes:
        ax.spines[['top', 'right']].set_visible(False)
        ax.grid(axis='y', color='#dcdbd5', lw=0.5)
        ax.set_axisbelow(True)
    gb = 1e9
    axes[0].plot(ts, st / gb, color=BLUE, lw=1.0)
    axes[0].set_ylim(0, st.max() / gb * 1.15)
    axes[0].text(0.5, 0.42, 'stored data [GB]', transform=axes[0].transAxes, ha='center', va='center', fontsize=7, bbox=dict(fc='white', ec='none', pad=0.6), zorder=5)
    axes[1].plot(tq, qu / gb, color=ORANGE, lw=0.9)
    lo, hi = qu.min() / gb, qu.max() / gb
    axes[1].set_ylim(np.floor(lo * 20) / 20, np.ceil(hi * 20) / 20 + 0.03)
    axes[1].text(0.015, 0.95, 'data and reserved slots in ISL queues [GB]', transform=axes[1].transAxes, ha='left', va='top', fontsize=7, bbox=dict(fc='white', ec='none', pad=0.6), zorder=5)
    axes[2].plot(tr, rv, color=AQUA, lw=0.9)
    r_lo = np.percentile(rv, 1)          # leave out the first seconds of the fill
    axes[2].set_ylim(np.floor(r_lo * 1000) / 1000 - 0.001, np.ceil(rv.max() * 1000) / 1000)
    axes[2].text(0.985, 0.1, 'mean round-trip time [s]', transform=axes[2].transAxes, ha='right', va='bottom', fontsize=7, bbox=dict(fc='white', ec='none', pad=0.6), zorder=5)
    axes[2].set_xlabel('time [s]', labelpad=1)
    axes[0].set_yticks([0, 10])
    axes[1].yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(0.1))
    axes[1].yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter('%.2f'))
    axes[2].yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(3, steps=[1, 2, 5, 10]))
    axes[2].yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter('%.3f'))
    t_end = max(ts.max(), tq.max())
    for i, ax in enumerate(axes):
        for ring, ls in (('UP', (0, (4, 2))), ('DOWN', (0, (1, 1.5)))):
            for t in switches[ring]:
                if t <= t_end:
                    ax.axvline(t, color='#5a5955', lw=0.6, ls=ls, zorder=0)
                    if i == 0:
                        ax.text(t, 1.02, ring.lower(), transform=ax.get_xaxis_transform(), ha='center',
                                va='bottom', fontsize=6.5, color='#1a1a1a')
    axes[0].set_xlim(0, t_end)
    os.makedirs(args.out, exist_ok=True)
    for fmt in args.format:
        path = os.path.join(args.out, f'{args.name}.{fmt}')
        fig.savefig(path, dpi=300 if fmt == 'png' else None, bbox_inches='tight', pad_inches=0.02)
        print('wrote', path)

    print(f'satellites: {n_pkt} (packet statistics), {n_queue} (queue statistics)')
    print(f'stored data: {format_bytes(st.min())} .. {format_bytes(st.max())} '
          f'({st.min() / args.packet_bytes:,.0f} .. {st.max() / args.packet_bytes:,.0f} packets)')
    print(f'data in ISL queues: {format_bytes(qu.min())} .. {format_bytes(qu.max())}')
    report(ts, st, tq, qu, tr, rv, switches, args)
    if len(rv):
        print(f'mean round-trip time: {rv.mean():.3f} s ({rv.min():.3f} .. {rv.max():.3f} s)')
    unit = f' (x {args.scale:g}, full-size packets; in the run: {dropped:,.0f} / {missing:,.0f})' if args.scale != 1 else ''
    print(f'dropped packets (end of run, all satellites): {dropped * args.scale:,.0f}{unit}')
    print(f'missing packets (end of run, all satellites): {missing * args.scale:,.0f}')


if __name__ == '__main__':
    main()