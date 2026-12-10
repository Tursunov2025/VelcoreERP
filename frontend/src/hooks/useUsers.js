import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { createUsersRequest, shouldReportUsersError } from "./usersRequest";

const REFRESH_INTERVAL_MS = 15000;

export function useUsers({ enabled = true, forLogin = false } = {}) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(enabled);
  const [settled, setSettled] = useState(false);
  const [error, setError] = useState("");
  const [errorCode, setErrorCode] = useState("");
  const gateRef = useRef(null);
  if (!gateRef.current) gateRef.current = createUsersRequest();

  const fetchUsers = useCallback(async () => {
    const attempt = gateRef.current.start();
    setLoading(true);
    setError("");
    setErrorCode("");

    try {
      const data = forLogin
        ? await api.getLoginUsers({ signal: attempt.signal })
        : await api.getUsers();
      if (!gateRef.current.isCurrent(attempt.id)) return;
      setUsers(Array.isArray(data) ? data : []);
      setSettled(true);
    } catch (err) {
      if (!shouldReportUsersError(err, gateRef.current.isCurrent(attempt.id))) return;
      setErrorCode(err.code || "users_error");
      setError(
        err.code === "request_timeout"
          ? "API response timed out"
          : err.message || "Foydalanuvchilarni yuklab bo'lmadi"
      );
      setSettled(true);
    } finally {
      if (gateRef.current.isCurrent(attempt.id)) setLoading(false);
    }
  }, [forLogin]);

  useEffect(() => {
    if (!enabled) return undefined;
    fetchUsers();
    if (forLogin) {
      return () => gateRef.current.cancel();
    }
    const intervalId = setInterval(fetchUsers, REFRESH_INTERVAL_MS);
    return () => {
      clearInterval(intervalId);
      gateRef.current.cancel();
    };
  }, [enabled, forLogin, fetchUsers]);

  const createUser = useCallback(
    async ({ username, password, role }) => {
      await api.createUser({ username, password, role });
      await fetchUsers();
    },
    [fetchUsers]
  );

  return { users, loading, settled, error, errorCode, fetchUsers, createUser };
}
