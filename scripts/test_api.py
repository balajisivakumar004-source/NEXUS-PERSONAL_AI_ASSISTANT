import urllib.request
import json

# Test endpoints
tasks_res = urllib.request.urlopen('http://localhost:3000/api/tasks')
tasks_data = json.loads(tasks_res.read().decode('utf-8'))
print('API /api/tasks:', tasks_data)

cal_res = urllib.request.urlopen('http://localhost:3000/api/calendar/events')
cal_data = json.loads(cal_res.read().decode('utf-8'))
print('API /api/calendar/events:', cal_data)

cal_alias_res = urllib.request.urlopen('http://localhost:3000/api/calendar')
cal_alias_data = json.loads(cal_alias_res.read().decode('utf-8'))
print('API /api/calendar alias:', cal_alias_data)
