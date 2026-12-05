export function createUsersRequest() {
  let generation = 0;
  let controller = null;

  return {
    start() {
      generation += 1;
      controller?.abort();
      controller = new AbortController();
      return { id: generation, signal: controller.signal };
    },
    isCurrent(id) {
      return id === generation;
    },
    cancel() {
      generation += 1;
      controller?.abort();
      controller = null;
    },
  };
}

export function shouldReportUsersError(error, isCurrent) {
  if (!isCurrent || !error) return false;
  return error.code !== "request_cancelled";
}
