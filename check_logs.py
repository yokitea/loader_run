import urllib.request, json
import ssl
ssl._create_default_https_context = ssl._create_unverified_context
req = urllib.request.Request('https://api.github.com/repos/yokitea/loader_run/actions/runs', headers={'Accept': 'application/vnd.github.v3+json'})
runs = json.loads(urllib.request.urlopen(req).read().decode())['workflow_runs'][:5]
for run in runs:
    print(f"\nWorkflow Run ID: {run['id']} Event: {run['event']} Status: {run['status']} Conclusion: {run['conclusion']} Created: {run['created_at']}")
    job_req = urllib.request.Request(f"https://api.github.com/repos/yokitea/loader_run/actions/runs/{run['id']}/jobs", headers={'Accept': 'application/vnd.github.v3+json'})
    jobs = json.loads(urllib.request.urlopen(job_req).read().decode())['jobs']
    for job in jobs:
        print(f"  Job: {job['name']} Status: {job['status']} Conclusion: {job.get('conclusion')} Started: {job['started_at']} Finished: {job.get('completed_at')}")
        if 'steps' in job:
            for step in job['steps']:
                print(f"    Step: {step['name']} Status: {step['status']} Conclusion: {step.get('conclusion')} Started: {step.get('started_at')} Finished: {step.get('completed_at')}")

