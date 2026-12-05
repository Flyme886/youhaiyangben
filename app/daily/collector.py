"""Server-side bridge to the existing independent media collector."""
import os
from contextlib import contextmanager
import re
import httpx
from fastapi import HTTPException


@contextmanager
def session():
    base = os.getenv('DAILY_COLLECTOR_URL', '').rstrip('/')
    username = os.getenv('DAILY_COLLECTOR_USERNAME', '')
    password = os.getenv('DAILY_COLLECTOR_PASSWORD', '')
    if not base or not username or not password:
        raise HTTPException(503, '日报采集服务尚未接入，请联系管理员配置')
    try:
        with httpx.Client(base_url=base, timeout=10, follow_redirects=False) as client:
            login = client.post('/api/auth/login', json={'username': username, 'password': password})
            if login.status_code != 200:
                raise HTTPException(503, '日报采集服务认证失败，请联系管理员检查配置')
            yield client
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, '日报采集服务暂时不可用，请稍后重试')


def request(client, method, path):
    response = client.request(method, path)
    if response.status_code == 409:
        raise HTTPException(409, '已有采集任务正在运行，请稍后查看进度')
    if response.status_code == 404:
        raise HTTPException(404, '未找到采集任务，请重新采集')
    response.raise_for_status()
    return response.json()


def call(method, path):
    with session() as client:
        return request(client, method, path)


def job_path(job_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', job_id):
        raise HTTPException(400, '采集任务编号无效')
    return '/api/media-reports/jobs/' + job_id


def public_job(job):
    if not isinstance(job, dict) or not job.get('job_id') or job.get('status') not in {'queued', 'running', 'completed', 'failed', 'cancelled'}:
        raise HTTPException(502, '日报采集状态响应异常')
    status = job['status']
    messages = {'queued': '等待采集', 'running': '正在采集网站文章',
                'completed': '采集完成', 'failed': '采集失败，请稍后重试',
                'cancelled': '采集已取消'}
    summary = job.get('summary') or job.get('crawl_summary') or {}
    # Do not forward upstream logs, credentials, source paths or raw exceptions.
    if not isinstance(summary, dict):
        summary = {}
    if summary.get('media_status') == 'failed' and status == 'completed':
        status = 'failed'
    if summary.get('media_status') == 'partial_success' and status == 'completed':
        messages['completed'] = '采集完成，部分来源暂时不可用'
    counts = {k: v for k, v in summary.items() if k.endswith('_count') and type(v) is int}
    return {'jobId': job.get('job_id', ''), 'status': status,
            'message': messages.get(status, '采集状态待确认'), 'counts': counts}



def collected_rows():
    rows = []
    with session() as client:
        for channel in ('sjtu', 'university', 'science_edu'):
            result = request(client, 'GET', '/api/media-reports?channel=' + channel + '&recent_hours=720&limit=500')
            if not isinstance(result, list) or any(not isinstance(item, dict) or not all(key in item for key in ('id', 'title', 'url')) for item in result):
                raise HTTPException(502, '日报素材响应格式异常')
            rows.extend({**item, 'report_channel': channel} for item in result)
    return rows


def collection_job(method, path):
    from .material_store import archive_collection
    result = public_job(call(method, path))
    archive_collection(result)
    return result
