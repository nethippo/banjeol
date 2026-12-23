"""Recheck noisy tails with old and new servers alive for the same time windows."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import random

from redis_perf import (INDEX, PREFIX, check_results, command_lines, corpus, cpu,
                        create, fill, index_metrics, now, percentiles, server)


def compare(args):
    data = dict(ops=10000, block=250, docs=10000, rounds=args.rounds, new_first=args.new_first, runs=[])
    clients = {}
    commands = command_lines(False)
    rows = list(corpus(data['docs']))
    rng = random.Random(20261223)
    with ExitStack() as stack:
        for name in (('new', 'old') if args.new_first else ('old', 'new')):
            module, lib, image = getattr(args, name)
            options = {'load-mode': 'lazy', 'library': str(lib), 'dictionary': str(image)}
            c = stack.enter_context(server(str(module.with_suffix('')), configured=False,
                                           config=options))
            clients[name] = c
            c.config_set('latency-tracking-info-percentiles', '50 95 99')
            create(c, INDEX, PREFIX, False)
            fill(c, rows)
            index_metrics(c, len(rows))
            result = check_results(c, commands, len(rows))
            assert data.setdefault('matches', result) == result
        for repetition in range(args.rounds):
            labels = args.cases[:]
            rng.shuffle(labels)
            for label in labels:
                cmd = commands[label]
                times, start = {}, {}
                for name, c in clients.items():
                    for _ in range(32):
                        c.execute_command(*cmd)
                    c.config_resetstat()
                    times[name] = []
                    start[name] = cpu(c)
                # Keep an equal number of blocks for both orderings.
                orders = [('old', 'new'), ('new', 'old')] * (data['ops'] // (2 * data['block']))
                rng.shuffle(orders)
                for order in orders:
                    for name in order:
                        c = clients[name]
                        for _ in range(data['block']):
                            t = now()
                            c.execute_command(*cmd)
                            times[name].append(now() - t)
                sample = dict(repetition=repetition + 1, label=label)
                for name, c in clients.items():
                    elapsed_cpu = cpu(c) - start[name]
                    stats = c.info('latencystats')['latency_percentiles_usec_' + cmd[0]]
                    assert c.info('commandstats')['cmdstat_' + cmd[0]]['calls'] == data['ops']
                    assert len(times[name]) == data['ops']
                    sample[name] = dict(**percentiles(times[name]), server_us=stats,
                                        cpu_us_op=1e6 * elapsed_cpu / data['ops'])
                data['runs'].append(sample)
                print(repetition + 1, label, *(sample[k]['p99_us'] for k in clients), flush=True)
                args.out.write_text(json.dumps(data, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--old', '--new'):
        parser.add_argument(flag, required=True, type=lambda x: Path(x).resolve(), nargs=3,
                            metavar=('MODULE.SO', 'LIBRARY', 'DICTIONARY'))
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=7)
    parser.add_argument('--new-first', action='store_true')
    parser.add_argument('--cases', nargs='+', choices=list(command_lines(False)),
                        default=['miss', 'derived', 'group_city'])
    if not __debug__:
        parser.error('Correctness checks require assertions')
    compare(parser.parse_args())
