import React, { useRef, useState } from "react";

export default function ImageDropzone({ label, value, onChange }) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);

  function readFile(file) {
    if (!file || !file.type.startsWith("image/")) return;
    const reader = new FileReader();
    reader.onload = () => onChange(String(reader.result));
    reader.readAsDataURL(file);
  }

  function handleDrop(e) {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) readFile(file);
  }

  function handleClear(e) {
    e.stopPropagation();
    if (inputRef.current) inputRef.current.value = "";
    onChange(null);
  }

  return (
    <div className="field">
      <span>{label}</span>
      <div
        className={`dropzone ${dragging ? "dragging" : ""} ${value ? "has-image" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <input
          ref={inputRef}
          type="file"
          accept="image/*"
          className="sr-only"
          onChange={(e) => readFile(e.target.files?.[0])}
        />
        {value ? (
          <>
            <img src={value} alt={label} className="dropzone-img" />
            <button
              type="button"
              className="dropzone-clear"
              onClick={handleClear}
              aria-label="清除图片"
            >
              ×
            </button>
          </>
        ) : (
          <div className="dropzone-placeholder">
            <span className="dropzone-plus">+</span>
            <span>点击或拖拽图片</span>
          </div>
        )}
      </div>
    </div>
  );
}
