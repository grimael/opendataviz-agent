"use client";

import React from "react";

interface IconProps {
  className?: string;
  size?: number;
}

/**
 * Exact OpenDataViz emblem from https://opendataviz.onrender.com/:
 * sharp 0px solid #0D0F12 square (cobalt #0047FF on hover) with bold white
 * monospace "OV" initials.
 */
export function BrandMark({
  className = "",
  size = 32,
}: IconProps) {
  return (
    <span
      className={`font-mono-term inline-flex shrink-0 items-center justify-center bg-[#0D0F12] text-white font-bold tracking-tight transition-colors duration-150 group-hover:bg-[#0047FF] hover:bg-[#0047FF] ${className}`}
      style={{
        width: size,
        height: size,
        fontSize: Math.max(10, Math.round(size * 0.38)),
      }}
      aria-hidden="true"
    >
      OV
    </span>
  );
}

export function IconPlus({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M8 2.5V13.5M2.5 8H13.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="square" />
    </svg>
  );
}

export function IconSend({ className = "", size = 15 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M2.5 8H13M13 8L8.5 3.5M13 8L8.5 12.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="square" />
    </svg>
  );
}

export function IconStop({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <rect x="3" y="3" width="10" height="10" fill="currentColor" />
    </svg>
  );
}

export function IconSparkGraph({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M2 12L5.8 7.8L9 10.2L14 4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
      <path d="M10.5 4H14V7.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

export function IconNodes({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <rect x="1.5" y="6" width="4" height="4" stroke="currentColor" strokeWidth="1.4" />
      <rect x="10.5" y="2" width="4" height="4" stroke="currentColor" strokeWidth="1.4" />
      <rect x="10.5" y="10" width="4" height="4" stroke="currentColor" strokeWidth="1.4" />
      <path d="M5.5 8L10.5 4M5.5 8L10.5 12" stroke="currentColor" strokeWidth="1.3" />
    </svg>
  );
}

export function IconTerminal({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <rect x="1.5" y="2.5" width="13" height="11" stroke="currentColor" strokeWidth="1.3" />
      <path d="M4.5 6L7 8L4.5 10M8.5 10H11.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="square" />
    </svg>
  );
}

export function IconShield({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M8 1.5L13.5 3.8V7.8C13.5 11.2 11.1 13.7 8 14.7C4.9 13.7 2.5 11.2 2.5 7.8V3.8L8 1.5Z" stroke="currentColor" strokeWidth="1.35" />
      <path d="M5.5 8L7.2 9.7L10.5 6.3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="square" />
    </svg>
  );
}

export function IconExport({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M8 2.5V10.5M8 10.5L5 7.5M8 10.5L11 7.5M2.5 12.5V13.5H13.5V12.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

export function IconExpand({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M9.5 2.5H13.5V6.5M6.5 13.5H2.5V9.5M13.5 2.5L9.2 6.8M2.5 13.5L6.8 9.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

export function IconClose({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M3.5 3.5L12.5 12.5M12.5 3.5L3.5 12.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

export function IconTrash({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M3 4.5H13M6.2 4.5V2.5H9.8V4.5M4.5 4.5L5.2 13.5H10.8L11.5 4.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="square" />
    </svg>
  );
}

export function IconLayers({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M8 2L14 5.2L8 8.4L2 5.2L8 2Z" stroke="currentColor" strokeWidth="1.3" />
      <path d="M2 8.2L8 11.4L14 8.2M2 11.2L8 14.4L14 11.2" stroke="currentColor" strokeWidth="1.3" />
    </svg>
  );
}

export function IconArrowUpRight({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M4 12L12 4M12 4H6M12 4V10" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

export function IconPanel({ className = "", size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <rect x="1.5" y="2.5" width="13" height="11" stroke="currentColor" strokeWidth="1.35" />
      <path d="M10 2.5V13.5" stroke="currentColor" strokeWidth="1.35" />
    </svg>
  );
}

export function IconMenu({ className = "", size = 16 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M2.5 4H13.5M2.5 8H13.5M2.5 12H13.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="square" />
    </svg>
  );
}

export function IconCopy({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <rect x="5" y="5" width="8.5" height="8.5" stroke="currentColor" strokeWidth="1.4" />
      <path d="M3 10.5H2.5V2.5H10.5V3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

export function IconCheck({ className = "", size = 13 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path d="M2.5 8.5L6.3 12L13.5 4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="square" />
    </svg>
  );
}
