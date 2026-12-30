"""StockGuard live telemetry collector.

Polls the Hadoop 2.6.2 REST endpoints on master every 10 seconds, adds host-local
Docker container state, and writes runtime/cluster.json + runtime/metrics/cluster.prom.
Consumed by Spring Boot /api/cluster and the StockGuard cluster page.
"""
import concurrent.futures, json, time, os, subprocess, shutil
from pathlib import Path
import requests

URLS = {
    'yarn': '8088/ws/v1/cluster/metrics',
    'nodes': '8088/ws/v1/cluster/nodes',
    'dfs': '50070/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo',
    'blocks': '50070/jmx?qry=Hadoop:service=NameNode,name=FSNamesystemState',
    'jobs': '19888/ws/v1/history/mapreduce/jobs',
}
NODE_NAMES = ['master', 'slave1', 'slave2']
NODE_IPS = {'master': 'master', 'slave1': 'slave1', 'slave2': 'slave2'}
NODE_ROLES = {'master': 'NameNode · ResourceManager · DataNode · NodeManager',
              'slave1': 'DataNode · NodeManager',
              'slave2': 'DataNode · NodeManager'}


def read(item):
    k, url = item
    t0 = time.monotonic()
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.get('http://master:' + url, timeout=3)
            r.raise_for_status()
            return k, r.json(), round((time.monotonic() - t0) * 1000, 1)
    except Exception:
        return k, None, round((time.monotonic() - t0) * 1000, 1)


def docker_snapshot():
    """Host-side Docker state for StockGuard stacks (no secrets, read-only)."""
    out = {'available': False, 'engine': None, 'containers': [], 'running': 0, 'total': 0,
           'projects': {}, 'error': None}
    if not shutil.which('docker'):
        out['error'] = 'docker CLI not found'
        return out
    try:
        ver = subprocess.run(['docker', 'version', '--format', '{{.Server.Version}}'],
                             capture_output=True, text=True, timeout=5, encoding='utf-8', errors='replace')
        if ver.returncode != 0:
            out['error'] = 'Docker engine is not running'
            return out
        out['available'] = True
        out['engine'] = (ver.stdout or '').strip()
        p = subprocess.run(['docker', 'ps', '-a', '--filter', 'name=stockguard', '--no-trunc',
                            '--format', '{{json .}}'], capture_output=True, text=True, timeout=7,
                           encoding='utf-8', errors='replace')
        for line in (p.stdout or '').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            name = r.get('Names') or r.get('Name') or ''
            project = ''
            for pref in ('stockguard-app-', 'stockguard-monitor-'):
                if name.startswith(pref):
                    project = pref[:-1]
            state = (r.get('State') or '').lower()
            status = r.get('Status') or ''
            out['containers'].append({
                'name': name,
                'project': project,
                'service': r.get('Service') or '',
                'image': (r.get('Image') or '').split('@')[0],
                'state': state,
                'status': status,
                'health': ('healthy' if 'healthy' in status.lower() and 'unhealthy' not in status.lower()
                           else 'unhealthy' if 'unhealthy' in status.lower() else ''),
                'ports': r.get('Ports') or '',
                'created': r.get('CreatedAt') or '',
                'command': (r.get('Command') or '')[:100],
            })
            out['projects'][project] = out['projects'].get(project, 0) + (1 if state == 'running' else 0)
        out['containers'].sort(key=lambda c: (c['project'], c['name']))
        out['total'] = len(out['containers'])
        out['running'] = sum(1 for c in out['containers'] if c['state'] == 'running')
    except Exception as e:
        out['error'] = type(e).__name__ + ': ' + str(e)[:120]
    return out


def _node_status(yarn_ok, dfs_ok, y, h, engine_ok):
    if not engine_ok:
        return '离线'
    y_state = y.get('state')
    d_state = h.get('adminState')
    lc = h.get('lastContact')
    if y_state == 'RUNNING' and d_state == 'In Service' and (lc is None or lc < 30):
        return '在线'
    if (yarn_ok and y_state == 'RUNNING') or (dfs_ok and d_state == 'In Service'):
        return '降级'
    return '异常'


def snapshot(raw, lat=None):
    lat = lat or {}
    d = dict(stamp=int(time.time()), sources={k: v is not None for k, v in raw.items()},
             latency=lat)
    d.update((raw['yarn'] or {}).get('clusterMetrics', {}))
    nm = {n['nodeHostName']: n for n in ((raw['nodes'] or {}).get('nodes') or {}).get('node', [])}
    info = (raw['dfs'] or {'beans': [{}]})['beans'][0]
    live = json.loads(info.get('LiveNodes', '{}'))
    b = (raw['blocks'] or {'beans': [{}]})['beans'][0]
    d.update(blocks=b.get('BlocksTotal'), missing=b.get('MissingBlocks'), under=b.get('UnderReplicatedBlocks'),
             live=len(live) if raw['dfs'] else None)
    d['dfsCapacity'] = sum(v.get('capacity', 0) for v in live.values()) if live else None
    d['dfsUsed'] = sum(v.get('usedSpace', 0) for v in live.values()) if live else None
    d['dfsRemaining'] = sum(v.get('remaining', 0) for v in live.values()) if live else None
    d['nodes'] = []
    for name in NODE_NAMES:
        n = nm.get(name, {})
        h = live.get(name, {})
        y_ok = bool(raw['nodes'])
        d_ok = bool(raw['dfs'])
        status = _node_status(y_ok, d_ok, n, h, bool(raw['nodes'] or raw['dfs']))
        yarn_state = n.get('state') or ('未注册' if y_ok else '未知')
        dfs_state = h.get('adminState') or ('未注册' if d_ok else '未知')
        d['nodes'].append(dict(
            name=name, ip=NODE_IPS[name], role=NODE_ROLES[name], status=status,
            is_master=name == 'master',
            yarn=dict(state=yarn_state,
                      usedMemoryMB=n.get('usedMemoryMB', 0),
                      availMemoryMB=n.get('availMemoryMB', 0),
                      usedVirtualCores=n.get('usedVirtualCores', 0),
                      numContainers=n.get('numContainers', 0),
                      nodeHTTPAddress=n.get('nodeHTTPAddress', ''),
                      lastHealthUpdate=n.get('lastHealthUpdate')),
            dfs=dict(adminState=dfs_state, lastContact=h.get('lastContact', 999),
                     usedSpace=h.get('usedSpace', 0), remaining=h.get('remaining', 0),
                     capacity=h.get('capacity', 0), numBlocks=h.get('numBlocks', 0)),
        ))
    # keep the legacy workers shape for older consumers / diagnostics
    d['workers'] = [dict(name=n['name'], status=n['status'], yarn=n['yarn'], dfs=n['dfs'])
                    for n in d['nodes'] if not n['is_master']]
    d['jobs'] = sorted(((raw['jobs'] or {}).get('jobs') or {}).get('job', []),
                       key=lambda j: j.get('finishTime', 0), reverse=True)[:8]
    d['docker'] = docker_snapshot()
    ok_nodes = sum(1 for n in d['nodes'] if n['status'] == '在线')
    d['onlineNodes'] = ok_nodes
    if not any(d['sources'].values()):
        d['state'] = '不可达'
    elif all(d['sources'].values()) and ok_nodes == 3:
        d['state'] = '在线'
    else:
        d['state'] = '降级'
    return d


def collect():
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        res = list(pool.map(read, URLS.items()))
    raw = {k: v for k, v, _ in res}
    lat = {k: ms for k, _, ms in res}
    return snapshot(raw, lat)


def publish(path, txt):
    p = Path(path)
    tmp = p.with_suffix('.tmp')
    tmp.write_bytes(txt.encode('utf8'))
    for attempt in range(10):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(.08)


def _history_sample(s):
    per = {}
    for n in s.get('nodes', []):
        y, f = n.get('yarn') or {}, n.get('dfs') or {}
        per[n['name']] = dict(mem=y.get('usedMemoryMB', 0), containers=y.get('numContainers', 0),
                              vcore=y.get('usedVirtualCores', 0), usedGB=round((f.get('usedSpace') or 0) / 2**30, 3),
                              blocks=f.get('numBlocks', 0), status=1 if n.get('status') == '在线' else 0)
    return dict(t=s['stamp'], used=s.get('allocatedMB'), tasks=s.get('containersAllocated'), nodes=per)


def main():
    history = []
    last_docker = None
    while True:
        t = time.monotonic()
        try:
            s = collect()
            history = (history + [_history_sample(s)])[-60:]
            s['history'] = history
            # carry forward docker project summary so the UI can show a stable stack state
            if s.get('docker', {}).get('available'):
                last_docker = s['docker']
            elif last_docker is not None:
                s['docker'] = dict(last_docker, available=False, error='Docker engine is not running')
            publish('runtime/cluster.json', json.dumps(s))
            metrics = ['stockguard_source_up{source="' + k + '"} ' + str(int(v)) for k, v in s['sources'].items()]
            for name, ms in (s.get('latency') or {}).items():
                metrics.append('stockguard_source_latency_ms{source="' + name + '"} ' + str(ms))
            metrics += ['stockguard_' + key + ' ' + str(s[key]) for key in
                        ['stamp', 'activeNodes', 'allocatedMB', 'availableMB', 'containersAllocated',
                         'appsRunning', 'appsFailed', 'blocks', 'under', 'missing', 'live', 'onlineNodes']
                        if s.get(key) is not None]
            for n in s.get('nodes', []):
                lbl = '{node="' + n['name'] + '"}'
                metrics += ['stockguard_node_memory_used_mb' + lbl + ' ' + str(n['yarn'].get('usedMemoryMB', 0)),
                            'stockguard_node_containers' + lbl + ' ' + str(n['yarn'].get('numContainers', 0)),
                            'stockguard_node_dfs_used_bytes' + lbl + ' ' + str(n['dfs'].get('usedSpace', 0)),
                            'stockguard_node_online' + lbl + ' ' + str(1 if n['status'] == '在线' else 0)]
            if s.get('docker', {}).get('available'):
                metrics += ['stockguard_docker_running ' + str(s['docker']['running']),
                            'stockguard_docker_total ' + str(s['docker']['total'])]
            Path('runtime/metrics').mkdir(exist_ok=True)
            publish('runtime/metrics/cluster.prom', '\n'.join(metrics) + '\n')
        except Exception as e:
            print(type(e).__name__, str(e)[:160], flush=True)
        time.sleep(max(1, 10 - time.monotonic() + t))


if __name__ == '__main__':
    main()
