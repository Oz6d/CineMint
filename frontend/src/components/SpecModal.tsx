import { useEffect, useMemo, useRef, useState } from "react";
import { Tag, Trash2, X } from "lucide-react";
import { api } from "../lib/api";
import { useToast } from "../lib/toast";
import { Badge, Button, Field, Input, Modal } from "./ui";

export type SpecTargetItem = {
  id: number;
  file_name: string;
};

type SpecItemView = {
  id: number;
  file_name: string;
  status: string;
  spec_tags: string[];
  auto_name: string;
  planned_name: string;
};

type SpecDetail = {
  text: string;
  field: string;
  label: string;
  status: "applied" | "ignored" | string;
  reason?: string;
};

type SpecResponse = {
  updated?: number;
  items: SpecItemView[];
  applied: SpecDetail[];
  field_order?: { field: string; label: string }[];
};

const QUICK_SPECS = [
  "2160p",
  "1080p",
  "720p",
  "WEB-DL",
  "WEBRip",
  "BluRay",
  "BDrip",
  "REMUX",
  "HDR",
  "DV",
  "HEVC",
  "x265",
  "AAC",
  "DTS-HD.MA",
  "TrueHD.7.1.Atmos",
  "DC",
  "加长版",
  "国语",
];

function collectSavedSpecs(rows: SpecItemView[]): string[] {
  const union: string[] = [];
  const seen = new Set<string>();
  for (const item of rows) {
    for (const spec of item.spec_tags || []) {
      const key = spec.toLocaleLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      union.push(spec);
    }
  }
  return union;
}

/**
 * 添加规格：把 1080p / AAC / WEBRip / BDrip / DV / DC 这类标签补进整理后的文件名。
 * 影序会判断每个规格属于哪类附加信息，并按影视库设置里的附加信息顺序拼接。
 */
export function SpecModal({
  open,
  items,
  title = "添加规格",
  onClose,
  onSaved,
}: {
  open: boolean;
  items: SpecTargetItem[];
  title?: string;
  onClose: () => void;
  onSaved?: (payload: SpecResponse) => void;
}) {
  const toast = useToast();
  const [value, setValue] = useState("");
  const [preview, setPreview] = useState<SpecResponse | null>(null);
  const [savedSpecs, setSavedSpecs] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const requestRef = useRef(0);
  const ids = useMemo(() => items.map((item) => item.id), [items]);

  useEffect(() => {
    if (!open) {
      setValue("");
      setPreview(null);
      setSavedSpecs([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(async () => {
      const seq = ++requestRef.current;
      setLoading(true);
      try {
        const result = await api.post<SpecResponse>("/api/items/specs/preview", {
          item_ids: ids,
          specs: value,
        });
        if (alive && seq === requestRef.current) {
          setPreview(result);
          if (!value.trim()) setSavedSpecs(collectSavedSpecs(result.items));
        }
      } catch {
        // 预览失败不打断输入，保存时会给出真实错误
      } finally {
        if (alive && seq === requestRef.current) setLoading(false);
      }
    }, 300);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [open, ids, value]);

  const applied = (preview?.applied || []).filter((entry) => entry.status === "applied");
  const ignored = (preview?.applied || []).filter((entry) => entry.status !== "applied");
  const fieldOrder = preview?.field_order || [];

  const save = async (specs: string, mode: "append" | "clear") => {
    if (!ids.length || busy) return;
    if (mode === "append" && !specs.trim()) {
      toast.error("请先输入规格，多个规格用英文逗号分隔");
      return;
    }
    setBusy(true);
    try {
      const result = await api.post<SpecResponse>("/api/items/specs", {
        item_ids: ids,
        specs,
        mode,
      });
      toast.success(
        mode === "clear"
          ? `已清空 ${result.updated ?? ids.length} 个文件的规格`
          : `已为 ${result.updated ?? ids.length} 个文件添加规格`,
      );
      onSaved?.(result);
      setValue("");
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "添加规格失败");
    } finally {
      setBusy(false);
    }
  };

  const removeSpec = async (spec: string) => {
    if (!ids.length || busy) return;
    setBusy(true);
    try {
      await api.post<SpecResponse>("/api/items/specs", {
        item_ids: ids,
        specs: spec,
        mode: "remove",
      });
      const refreshed = await api.post<SpecResponse>("/api/items/specs/preview", {
        item_ids: ids,
        specs: value,
      });
      setPreview(refreshed);
      setSavedSpecs(collectSavedSpecs(refreshed.items));
      onSaved?.(refreshed);
      toast.success(`已删除规格 ${spec}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除规格失败");
    } finally {
      setBusy(false);
    }
  };

  const addQuick = (spec: string) => {
    setValue((current) => {
      const parts = current
        .split(/[,，]/)
        .map((part) => part.trim())
        .filter(Boolean);
      if (parts.some((part) => part.toLocaleLowerCase() === spec.toLocaleLowerCase())) {
        return current;
      }
      return [...parts, spec].join(",");
    });
  };

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!busy) onClose();
      }}
      title={title}
      width="max-w-2xl"
      footer={
        <>
          <Button
            className="mr-auto"
            onClick={() => void save("", "clear")}
            disabled={busy || !savedSpecs.length}
            title="清除这些文件上已添加的规格，回到从文件名解析的附加信息"
          >
            <Trash2 size={14} /> 清空已添加规格
          </Button>
          <Button variant="primary" loading={busy} onClick={() => void save(value, "append")}>
            保存规格
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5 text-[11px] text-slate-400">
          将作用于 <span className="font-semibold text-slate-200">{ids.length}</span> 个文件
          {items.length === 1 ? (
            <>
              ：<span className="break-all font-mono text-slate-300">{items[0]?.file_name}</span>
            </>
          ) : null}
        </div>

        {savedSpecs.length ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-500">已添加规格</span>
            {savedSpecs.map((spec) => (
              <span key={spec} className="group relative inline-flex items-center">
                <Badge tone="mint">{spec}</Badge>
                <button
                  type="button"
                  aria-label={`删除规格 ${spec}`}
                  title={`删除 ${spec}`}
                  disabled={busy}
                  onClick={() => void removeSpec(spec)}
                  className="absolute -right-1 -top-1 hidden h-4 w-4 items-center justify-center rounded-full border border-mint-400/40 bg-ink-900 text-mint-200 shadow transition hover:border-rose-400/60 hover:text-rose-200 focus:flex group-hover:flex"
                >
                  <X size={10} />
                </button>
              </span>
            ))}
          </div>
        ) : null}

        <Field
          label="规格（多个用英文逗号分隔）"
          hint="影序会先判断规格类型（分辨率 / HDR / 来源 / 版本 / 发布标签 / 视频编码 / 音频），再按「命名与刮削 → 附加信息顺序」自动排序写入整理后的文件名，输入顺序不影响结果。"
        >
          <Input
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") void save(value, "append");
            }}
            placeholder="1080p,AAC,WEBRIP,BDrip,DV,DC"
            autoFocus
            className="font-mono text-[12px]"
          />
        </Field>

        <div className="flex flex-wrap gap-1.5">
          {QUICK_SPECS.map((spec) => (
            <button
              key={spec}
              type="button"
              onClick={() => addQuick(spec)}
              className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-slate-400 transition hover:border-mint-400/40 hover:text-mint-200"
            >
              + {spec}
            </button>
          ))}
        </div>

        {value.trim() ? (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {applied.length ? (
              <>
                <span className="text-slate-500">识别为</span>
                {applied.map((entry) => (
                  <Badge key={`${entry.field}-${entry.text}`} tone="sky">
                    {entry.text} · {entry.label}
                  </Badge>
                ))}
              </>
            ) : null}
            {ignored.map((entry) => (
              <Badge key={`ignored-${entry.text}`} tone="amber">
                {entry.text} · {entry.reason || "未采用"}
              </Badge>
            ))}
          </div>
        ) : null}

        {fieldOrder.length ? (
          <div className="text-[10px] leading-relaxed text-slate-500">
            当前附加信息顺序：
            {fieldOrder.map((entry) => entry.label).join(" · ")}
          </div>
        ) : null}

        <div className="rounded-xl border border-white/[0.06] bg-white/[0.02]">
          <div className="flex items-center justify-between border-b border-white/[0.06] px-3.5 py-2 text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <Tag size={12} /> 整理后文件名预览
            </span>
            {loading ? <span className="text-slate-500">计算中…</span> : null}
          </div>
          <div className="max-h-56 space-y-2 overflow-y-auto px-3.5 py-2.5">
            {(preview?.items || []).slice(0, 20).map((item) => (
              <div key={item.id} className="text-[11px] leading-relaxed">
                <div className="truncate font-mono text-slate-500">{item.file_name}</div>
                <div className="break-all font-mono text-mint-200">→ {item.planned_name}</div>
              </div>
            ))}
            {preview && !preview.items.length ? (
              <div className="text-[11px] text-slate-500">没有可预览的文件</div>
            ) : null}
          </div>
        </div>
      </div>
    </Modal>
  );
}
