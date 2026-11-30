import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import Card from "../../components/ui/Card";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import { api } from "../../api/client";
import { useLocale } from "../../context/LocaleContext";

export default function PublicProjectPassportPage() {
  const { token } = useParams();
  const { t } = useLocale();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.publicProjectPassport(token)
      .then(setData)
      .catch((e) => setError(e?.message || t("traceability.error")));
  }, [token, t]);

  if (error) return <ErrorAlert message={error} />;
  if (!data) {
    return <div className="flex min-h-[35vh] items-center justify-center"><LoadingSpinner label={t("traceability.loading")} /></div>;
  }

  const project = data.project || {};
  const products = data.products || [];
  const operations = data.operations || [];
  const materials = data.materials || [];
  const packages = data.packages || [];
  const costs = data.costs || {};

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <Card>
        <p className="text-xs uppercase tracking-wide text-[var(--brand-muted)]">PROJECT QR</p>
        <h1 className="mt-1 text-2xl font-bold">{data.passport?.passport_number || "—"}</h1>
        <p className="mt-2 text-xl font-semibold">{project.code} — {project.name}</p>
        <p className="mt-2 text-sm">Mijoz: {project.customer_name || "—"}</p>
        <p className="text-sm">Manzil: {[project.destination_region, project.destination_city, project.site_name].filter(Boolean).join(", ") || "—"}</p>
        <p className="mt-2 text-sm">Holat: {project.status || "—"}</p>
      </Card>

      <Card>
        <h2 className="mb-3 text-lg font-bold">Mahsulotlar</h2>
        <div className="space-y-3">
          {products.map((product) => (
            <div key={product.project_line_id} className="rounded-xl border p-4">
              <div className="flex flex-wrap justify-between gap-2">
                <div>
                  <p className="font-bold">{product.code} — {product.name}</p>
                  <p className="text-sm">Miqdor: {product.quantity}</p>
                </div>
                <p className="text-sm">Ishlab chiqarilgan: {product.produced_quantity}</p>
              </div>
              {product.product_qr?.length > 0 && (
                <div className="mt-3 rounded-lg border p-3">
                  <p className="mb-2 text-sm font-semibold">Product QR</p>
                  <div className="space-y-2">
                    {product.product_qr.map((qr) => (
                      <div key={qr.qr_token} className="rounded-lg border p-2 text-sm">
                        <p><b>{qr.serial_number}</b> — {qr.status || "—"}</p>
                        <p className="break-all text-xs text-[var(--brand-muted)]">{qr.qr_data || "—"}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {product.details?.length > 0 && (
                <div className="mt-3 space-y-2">
                  {product.details.map((detail) => (
                    <div key={detail.id} className="rounded-lg border p-3 text-sm">
                      <b>{detail.code}</b> — {detail.name}
                      <span className="ml-2">× {detail.gross_required_quantity}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <h2 className="mb-3 text-lg font-bold">Ishlab chiqarish operatsiyalari</h2>
        <div className="space-y-2">
          {operations.map((op) => (
            <div key={op.id} className="rounded-xl border p-3 text-sm">
              <div className="flex flex-wrap justify-between gap-2">
                <b>{op.stage?.name || op.operation_type || "—"}</b>
                <span>{op.occurred_at || "—"}</span>
              </div>
              <p>Miqdor: {op.quantity} | Qabul: {op.accepted_quantity} | Rad: {op.rejected_quantity} | Qayta ishlash: {op.rework_quantity}</p>
              {op.participants?.length > 0 && (
                <p className="mt-1">Ishchilar: {op.participants.map((p) => p.full_name || "—").join(", ")}</p>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <h2 className="mb-3 text-lg font-bold">Materiallar</h2>
        <div className="space-y-2">
          {materials.map((m, i) => (
            <div key={m.id || i} className="flex flex-wrap justify-between gap-2 rounded-lg border p-3 text-sm">
              <span>{m.code} — {m.name}</span>
              <span>{m.quantity} {m.unit} × {m.unit_cost} = {m.total_cost}</span>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <h2 className="mb-3 text-lg font-bold">Paketlar</h2>
        {packages.length ? packages.map((pkg, i) => (
          <div key={pkg.id || i} className="rounded-lg border p-3 text-sm">
            {pkg.package_number || pkg.code || `Paket ${i + 1}`}
          </div>
        )) : <p className="text-sm text-[var(--brand-muted)]">Paket mavjud emas.</p>}
      </Card>

      <Card>
        <h2 className="mb-3 text-lg font-bold">Tannarx</h2>
        <div className="grid gap-2 sm:grid-cols-2">
          <div>Material: <b>{costs.material ?? 0}</b></div>
          <div>Bo‘yoq: <b>{costs.paint ?? 0}</b></div>
          <div>Qadoqlash: <b>{costs.packaging ?? 0}</b></div>
          <div>Boshqa: <b>{costs.other ?? 0}</b></div>
          <div className="sm:col-span-2 border-t pt-2 text-lg">Jami: <b>{costs.total ?? 0}</b></div>
        </div>
      </Card>
    </div>
  );
}
