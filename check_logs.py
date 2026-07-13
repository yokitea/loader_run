import urllib.request, json

req = urllib.request.Request('https://api.github.com/repos/yokitea/loader_run/actions/runs', headers={'Authorization': 'Bearer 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', 'Accept': 'application/vnd.github.v3+json'})
run_id = json.loads(urllib.request.urlopen(req).read().decode())['workflow_runs'][0]['id']

job_req = urllib.request.Request(f'https://api.github.com/repos/yokitea/loader_run/actions/runs/{run_id}/jobs', headers={'Authorization': 'Bearer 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', 'Accept': 'application/vnd.github.v3+json'})
jobs = json.loads(urllib.request.urlopen(job_req).read().decode())['jobs']
for j in jobs:
    print(f"Job: {j['name']} Status: {j['conclusion']}")
    if j['conclusion'] == 'failure':
        log_req = urllib.request.Request(f"https://api.github.com/repos/yokitea/loader_run/actions/jobs/{j['id']}/logs", headers={'Authorization': 'Bearer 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'})
        try:
            logs = urllib.request.urlopen(log_req).read().decode()
            print(logs[-2000:])
        except Exception as e:
            print('Could not fetch logs', e)
