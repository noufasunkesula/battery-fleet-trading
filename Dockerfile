# One image, many Lambda handlers (selected via image_config.command in Terraform).
FROM public.ecr.aws/lambda/python:3.13-arm64

COPY requirements.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt \
 && find / -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null; true

COPY vpp/ ${LAMBDA_TASK_ROOT}/vpp/
COPY services/ ${LAMBDA_TASK_ROOT}/services/

CMD ["services.handlers.plan"]
