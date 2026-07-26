import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useRef, useEffect, useCallback } from 'react'
import { useParams } from 'react-router-dom'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('DatasetDetailPage')

interface Dataset {
  id: number
  name: string
  class_names: string[]
  image_count: number
}

interface Annotation {
  bbox: [number, number, number, number]
  class_id: number
}

interface DatasetImage {
  id: number
  image_path: string
  annotations: Annotation[]
  source: string
}

export default function DatasetDetailPage() {
  useEffect(() => {
    logger.debug('DatasetDetailPage mounted')
    return () => logger.debug('DatasetDetailPage unmounted')
  }, [])

  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const [currentIdx, setCurrentIdx] = useState(0)
  const [drawing, setDrawing] = useState(false)
  const [startPos, setStartPos] = useState<{ x: number; y: number } | null>(null)
  const [tempBox, setTempBox] = useState<{ x: number; y: number; w: number; h: number } | null>(null)
  const [selectedClass, setSelectedClass] = useState(0)
  const [selectedBox, setSelectedBox] = useState<number | null>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const imgRef = useRef<HTMLImageElement>(null)

  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000'

  const { data: dataset } = useQuery({
    queryKey: ['dataset', id],
    queryFn: () => apiFetch<Dataset>(`/api/datasets/${id}/`),
  })

  const { data: images = [] } = useQuery({
    queryKey: ['dataset-images', id],
    queryFn: () => apiFetch<{ results: DatasetImage[] }>(`/api/datasets/${id}/images/`).then(r => r.results),
  })

  const currentImage = images[currentIdx]

  const saveMutation = useMutation({
    mutationFn: (annotations: Annotation[]) =>
      apiFetch(`/api/annotations/${currentImage.id}/`, {
        method: 'PUT',
        body: JSON.stringify({ annotations }),
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['dataset-images', id] }),
  })

  const navigate = useCallback((dir: number) => {
    if (currentImage) {
      saveMutation.mutate(currentImage.annotations)
    }
    setCurrentIdx(prev => Math.max(0, Math.min(images.length - 1, prev + dir)))
    setSelectedBox(null)
  }, [currentImage, images.length, saveMutation])

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'ArrowLeft') navigate(-1)
      else if (e.key === 'ArrowRight') navigate(1)
      else if (e.key === 'Delete' && selectedBox !== null && currentImage) {
        const newAnnotations = currentImage.annotations.filter((_, i) => i !== selectedBox)
        currentImage.annotations = newAnnotations
        setSelectedBox(null)
        drawOverlay()
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [navigate, selectedBox, currentImage])

  const drawOverlay = useCallback(() => {
    const canvas = canvasRef.current
    const img = imgRef.current
    if (!canvas || !img) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    canvas.width = img.naturalWidth
    canvas.height = img.naturalHeight
    ctx.clearRect(0, 0, canvas.width, canvas.height)

    if (currentImage) {
      currentImage.annotations.forEach((ann, i) => {
        const [cx, cy, w, h] = ann.bbox
        const x = (cx - w / 2) * canvas.width
        const y = (cy - h / 2) * canvas.height
        const bw = w * canvas.width
        const bh = h * canvas.height

        ctx.strokeStyle = i === selectedBox ? '#ff0000' : '#00ff00'
        ctx.lineWidth = i === selectedBox ? 3 : 2
        ctx.strokeRect(x, y, bw, bh)

        const label = dataset?.class_names[ann.class_id] || `class_${ann.class_id}`
        ctx.fillStyle = ctx.strokeStyle
        ctx.font = '14px sans-serif'
        ctx.fillText(label, x + 2, y - 4)
      })
    }

    if (tempBox) {
      ctx.strokeStyle = '#ffff00'
      ctx.lineWidth = 2
      ctx.setLineDash([5, 5])
      ctx.strokeRect(tempBox.x * canvas.width, tempBox.y * canvas.height, tempBox.w * canvas.width, tempBox.h * canvas.height)
      ctx.setLineDash([])
    }
  }, [currentImage, selectedBox, tempBox, dataset])

  useEffect(() => { drawOverlay() }, [drawOverlay])

  const getRelPos = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current!.getBoundingClientRect()
    return { x: (e.clientX - rect.left) / rect.width, y: (e.clientY - rect.top) / rect.height }
  }

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const pos = getRelPos(e)
    if (currentImage) {
      const clickedIdx = currentImage.annotations.findIndex(ann => {
        const [cx, cy, w, h] = ann.bbox
        return pos.x >= cx - w / 2 && pos.x <= cx + w / 2 && pos.y >= cy - h / 2 && pos.y <= cy + h / 2
      })
      if (clickedIdx >= 0) {
        setSelectedBox(clickedIdx)
        drawOverlay()
        return
      }
    }
    setSelectedBox(null)
    setDrawing(true)
    setStartPos(pos)
  }

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!drawing || !startPos) return
    const pos = getRelPos(e)
    setTempBox({
      x: Math.min(startPos.x, pos.x),
      y: Math.min(startPos.y, pos.y),
      w: Math.abs(pos.x - startPos.x),
      h: Math.abs(pos.y - startPos.y),
    })
  }

  const handleMouseUp = () => {
    if (!drawing || !tempBox || !currentImage) {
      setDrawing(false)
      setStartPos(null)
      setTempBox(null)
      return
    }
    if (tempBox.w > 0.01 && tempBox.h > 0.01) {
      const cx = tempBox.x + tempBox.w / 2
      const cy = tempBox.y + tempBox.h / 2
      currentImage.annotations.push({ bbox: [cx, cy, tempBox.w, tempBox.h], class_id: selectedClass })
    }
    setDrawing(false)
    setStartPos(null)
    setTempBox(null)
    drawOverlay()
  }

  if (!dataset) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">{dataset.name} — Annotation</h1>
        <div className="text-sm text-gray-500">
          {images.length > 0 ? `${currentIdx + 1} / ${images.length}` : 'No images'}
        </div>
      </div>

      <div className="flex gap-4">
        <div className="flex-1">
          {currentImage ? (
            <div className="relative inline-block">
              <img
                ref={imgRef}
                src={`${apiUrl}/media/${currentImage.image_path}`}
                alt=""
                className="max-w-full"
                onLoad={drawOverlay}
              />
              <canvas
                ref={canvasRef}
                className="absolute top-0 left-0 w-full h-full cursor-crosshair"
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
              />
            </div>
          ) : (
            <div className="text-gray-500">No images in this dataset.</div>
          )}

          <div className="flex gap-2 mt-2">
            <button onClick={() => navigate(-1)} disabled={currentIdx <= 0} className="bg-gray-200 px-3 py-1 rounded disabled:opacity-50">
              ← Prev
            </button>
            <button onClick={() => navigate(1)} disabled={currentIdx >= images.length - 1} className="bg-gray-200 px-3 py-1 rounded disabled:opacity-50">
              Next →
            </button>
            <button onClick={() => currentImage && saveMutation.mutate(currentImage.annotations)} className="bg-blue-600 text-white px-3 py-1 rounded ml-auto">
              Save
            </button>
          </div>
        </div>

        <div className="w-48 space-y-3">
          <div>
            <h3 className="font-medium text-sm mb-1">Class</h3>
            <select value={selectedClass} onChange={e => setSelectedClass(Number(e.target.value))} className="border rounded p-1 w-full text-sm">
              {dataset.class_names.map((cn, i) => <option key={i} value={i}>{cn}</option>)}
            </select>
          </div>

          <div>
            <h3 className="font-medium text-sm mb-1">Annotations ({currentImage?.annotations.length || 0})</h3>
            <div className="space-y-1 max-h-60 overflow-auto">
              {currentImage?.annotations.map((ann, i) => (
                <div
                  key={i}
                  className={`text-xs p-1 rounded cursor-pointer ${i === selectedBox ? 'bg-blue-100 border border-blue-400' : 'bg-gray-50'}`}
                  onClick={() => { setSelectedBox(i); drawOverlay() }}
                >
                  {dataset.class_names[ann.class_id] || `class_${ann.class_id}`}
                </div>
              ))}
            </div>
          </div>

          <div className="text-xs text-gray-400">
            <p>Click+drag: draw box</p>
            <p>Click box: select</p>
            <p>Delete key: remove</p>
            <p>Arrow keys: navigate</p>
          </div>
        </div>
      </div>
    </div>
  )
}
