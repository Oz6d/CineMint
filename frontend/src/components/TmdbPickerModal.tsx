import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { api } from "../lib/api";
import { useToast } from "../lib/toast";
import { Badge, Button, Input, Modal, Poster, Select, Spinner } from "./ui";

export interface TmdbPick {
  tmdb_id: number;
  media_type: "tv" | "movie";
  title: string;
  year?: number | null;
}

export function TmdbPickerModal({
  open,
  initialType = "tv",
  onClose,
  onPick,
}: {
  open: boolean;
  initialType?: "tv" | "movie" | "";
  onClose: () => void;
  onPick: (pick: TmdbPick) => void;
}) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [mediaType, setMediaType] = useState<string>(initialType || "");
  const [results, setResults] = useState<any[] | null>(null);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setMediaType(initialType || "");
    setResults(null);
    setPage(1);
    setPages(1);
  }, [open, initialType]);

  const runSearch = async (targetPage = 1) => {
    const text = query.trim();
    if (!text) return;
    setSearching(true);
    try {
      const data = await api.post<{ results: any[]; page?: number; total_pages?: number }>(
        "/api/items/search",
        { query: text, media_type: mediaType, page: Math.max(1, targetPage) },
      );
      setResults(data.results || []);
      setPage(data.page || Math.max(1, targetPage));
      setPages(data.total_pages || 1);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "搜索失败");
    } finally {
      setSearching(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="选择固定匹配的 TMDb 作品" width="max-w-2xl">
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Input
            className="min-w-[200px] flex-1"
            value={query}
            placeholder="输入剧集 / 电影名称，支持中英文"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") void runSearch(1);
            }}
          />
          <Select
            className="w-28"
            value={mediaType}
            onChange={(event) => setMediaType(event.target.value)}
          >
            <option value="">全部</option>
            <option value="tv">剧集</option>
            <option value="movie">电影</option>
          </Select>
          <Button onClick={() => void runSearch(1)} loading={searching}>
            <Search size={14} /> 搜索
          </Button>
        </div>

        {results === null ? (
          <p className="text-[11px] text-slate-500">
            搜索并选择作品后，订阅会自动把转存的文件绑定到这部作品，不再依赖文件名识别。
          </p>
        ) : searching ? (
          <div className="flex justify-center py-8">
            <Spinner />
          </div>
        ) : results.length === 0 ? (
          <p className="text-[11px] text-slate-500">没有找到结果，换个关键词或切换类型再试。</p>
        ) : (
          <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
            {results.map((candidate) => (
              <div
                key={`${candidate.media_type}-${candidate.tmdb_id}`}
                className="flex items-center gap-3 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2.5"
              >
                <Poster
                  url={candidate.poster_url}
                  title={candidate.title}
                  rounded="rounded-lg"
                  className="h-16 w-11 shrink-0"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-[13px] text-slate-100">{candidate.title}</span>
                    <Badge tone={candidate.media_type === "tv" ? "sky" : "mint"}>
                      {candidate.media_type === "tv" ? "剧集" : "电影"}
                    </Badge>
                    {candidate.year ? (
                      <span className="text-[11px] text-slate-500">{candidate.year}</span>
                    ) : null}
                    <span className="text-[10px] text-slate-600">#{candidate.tmdb_id}</span>
                  </div>
                  <div className="mt-0.5 line-clamp-2 text-[11px] text-slate-500">
                    {candidate.original_title && candidate.original_title !== candidate.title
                      ? `${candidate.original_title} · `
                      : ""}
                    {candidate.overview || "暂无简介"}
                  </div>
                </div>
                <Button
                  variant="primary"
                  className="px-2.5 py-1.5 text-[11px]"
                  onClick={() => {
                    onPick({
                      tmdb_id: Number(candidate.tmdb_id),
                      media_type: candidate.media_type === "movie" ? "movie" : "tv",
                      title: String(candidate.title || ""),
                      year: candidate.year ?? null,
                    });
                    onClose();
                  }}
                >
                  选择
                </Button>
              </div>
            ))}
          </div>
        )}

        {results !== null && pages > 1 ? (
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <Button
              className="px-2.5 py-1.5 text-[11px]"
              disabled={searching || page <= 1}
              onClick={() => void runSearch(page - 1)}
            >
              上一页
            </Button>
            <span>
              第 {page} / {pages} 页
            </span>
            <Button
              className="px-2.5 py-1.5 text-[11px]"
              disabled={searching || page >= pages}
              onClick={() => void runSearch(page + 1)}
            >
              下一页
            </Button>
          </div>
        ) : null}
      </div>
    </Modal>
  );
}
