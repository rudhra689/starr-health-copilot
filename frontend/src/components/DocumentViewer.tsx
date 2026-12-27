import React, { useState } from 'react'
import { ExternalLink, FileImage, ZoomIn, ZoomOut } from 'lucide-react'
import type { DocumentInfo, DocumentPageInfo } from '../types'

interface DocumentViewerProps {
  documents: DocumentInfo[]
  selectedDocId: number | null
  selectedPageNum: number
  highlightBbox: [number, number, number, number] | null
  highlightLabel?: string
  onSelectPage: (docId: number, pageNum: number) => void
}

export function DocumentViewer({
  documents,
  selectedDocId,
  selectedPageNum,
  highlightBbox,
  highlightLabel,
  onSelectPage,
}: DocumentViewerProps) {
  const [zoom, setZoom] = useState(1)
  const [showOcrText, setShowOcrText] = useState(false)

  if (!documents || documents.length === 0) {
    return (
      <div className="h-96 flex flex-col items-center justify-center bg-slate-100 rounded-xl border border-slate-200 text-slate-500 text-sm">
        <FileImage className="w-8 h-8 mb-2 text-slate-400" />
        No documents attached to this claim.
      </div>
    )
  }

  const activeDoc = documents.find((d) => d.id === selectedDocId) || documents[0]
  const activePage: DocumentPageInfo | undefined =
    activeDoc.pages.find((p) => p.page_number === selectedPageNum) || activeDoc.pages[0]

  const imgW = activePage?.image_width || 1000
  const imgH = activePage?.image_height || 1400

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex flex-col overflow-hidden h-full">
      {/* Document Tabs */}
      <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 flex items-center gap-1.5 overflow-x-auto">
        {documents.map((doc) => {
          const active = doc.id === activeDoc.id
          return (
            <button
              key={doc.id}
              onClick={() => onSelectPage(doc.id, 1)}
              className={`shrink-0 px-2.5 py-1.5 rounded-md text-xs font-medium transition-colors border ${
                active
                  ? 'bg-navy-900 text-white border-navy-900'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
              title={`${doc.filename} (${doc.primary_category || 'other'})`}
            >
              <span className="uppercase text-[10px] opacity-75 mr-1.5">{doc.primary_category || 'doc'}</span>
              {doc.filename}
            </button>
          )
        })}
      </div>

      {/* Controls Bar */}
      <div className="px-3 py-2 border-b border-slate-100 flex items-center justify-between text-xs text-slate-600 bg-white">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-navy-900 capitalize">
            {activePage?.category || 'other'}
          </span>
          <span className="text-slate-400">·</span>
          <span>
            Page {activePage?.page_number || 1} of {activeDoc.page_count}
          </span>
          {activeDoc.page_count > 1 && (
            <div className="flex gap-1 ml-1">
              {activeDoc.pages.map((p) => (
                <button
                  key={p.id}
                  onClick={() => onSelectPage(activeDoc.id, p.page_number)}
                  className={`px-1.5 py-0.5 rounded border text-[11px] ${
                    p.page_number === activePage?.page_number
                      ? 'bg-teal-600 text-white border-teal-600'
                      : 'border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  {p.page_number}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowOcrText((v) => !v)}
            className={`px-2 py-1 rounded border text-[11px] font-medium ${
              showOcrText
                ? 'bg-teal-50 text-teal-700 border-teal-200'
                : 'border-slate-200 hover:bg-slate-50'
            }`}
          >
            {showOcrText ? 'Show Image' : 'Show OCR Text'}
          </button>
          <button
            onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.2).toFixed(1)))}
            className="p-1 rounded border border-slate-200 hover:bg-slate-50"
            title="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <span className="w-10 text-center tabular-nums">{Math.round(zoom * 100)}%</span>
          <button
            onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.2).toFixed(1)))}
            className="p-1 rounded border border-slate-200 hover:bg-slate-50"
            title="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <a
            href={activeDoc.file_url}
            target="_blank"
            rel="noreferrer"
            className="p-1 rounded border border-slate-200 hover:bg-slate-50"
            title="Open original document"
          >
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </div>

      {/* Viewer Canvas */}
      <div className="flex-1 overflow-auto bg-slate-100 p-4 min-h-[500px] max-h-[760px]">
        {showOcrText ? (
          <pre className="bg-white rounded-lg border border-slate-200 p-4 text-xs text-slate-800 whitespace-pre-wrap font-mono leading-relaxed">
            {activePage?.ocr_text || 'No OCR text extracted for this page.'}
          </pre>
        ) : activePage ? (
          <div className="flex justify-center">
            <div
              className="relative shadow-md bg-white border border-slate-200 inline-block"
              style={{ width: `${Math.round(zoom * 100)}%`, maxWidth: '100%' }}
            >
              <img
                src={activePage.image_url}
                alt={`${activeDoc.filename} page ${activePage.page_number}`}
                className="w-full h-auto block select-none"
              />
              {highlightBbox && (
                <div
                  className="absolute border-2 border-teal-500 bg-teal-400/20 rounded-sm pointer-events-none transition-all"
                  style={{
                    left: `${(highlightBbox[0] / imgW) * 100}%`,
                    top: `${(highlightBbox[1] / imgH) * 100}%`,
                    width: `${Math.max(2, ((highlightBbox[2] - highlightBbox[0]) / imgW) * 100)}%`,
                    height: `${Math.max(1.5, ((highlightBbox[3] - highlightBbox[1]) / imgH) * 100)}%`,
                  }}
                >
                  {highlightLabel && (
                    <span className="absolute -top-5 left-0 bg-teal-600 text-white text-[10px] font-semibold px-1.5 py-0.5 rounded whitespace-nowrap shadow">
                      {highlightLabel}
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="text-center text-sm text-slate-500 py-12">Page image unavailable.</div>
        )}
      </div>
    </div>
  )
}
