import requests
res = requests.post("http://127.0.0.1:8000/api/project/init", json={"target_dir": "/tmp/test_project", "project_metadata": {"project_type": "movie", "project_title": "Test Title"}})
print(res.status_code, res.text)
