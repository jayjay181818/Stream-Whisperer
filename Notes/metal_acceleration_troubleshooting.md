# Metal Acceleration Troubleshooting Guide

## Issue Resolution: Model Selection Filtering

Based on your successful Metal acceleration setup, the model selection has been optimized:

## Problem Identified
- **MPS Models**: Hidden due to sparse tensor incompatibility issues
- **Root Cause**: PyTorch MPS has known issues with `aten::_sparse_coo_tensor_with_dims_and_tensors`
- **Solution**: Prioritize working Metal acceleration via whisper.cpp

## Current Model Selection ✅

The application now intelligently filters models to show only working options:

### **macOS (your system)**:
- 🚀 **Metal Acceleration**: `small (Whisper.cpp - METAL ACCELERATION)` - ~15x speedup
- 🔧 **CPU Fallback**: `small (Faster - CPU)` - ~4x speedup vs standard Whisper
- ⚠️ **MPS Models**: Hidden (only shown if whisper.cpp unavailable)

### **Model Priority Order**:
1. **whisper.cpp Metal** - Fastest, working GPU acceleration
2. **faster-whisper CPU** - Reliable, efficient CPU processing  
3. **Whisper MPS** - Only as last resort fallback when Metal unavailable

## Your Current Status ✅

From your logs, Metal acceleration is working perfectly:
- ✅ **Metal Backend**: `using Metal backend`
- ✅ **GPU Detection**: `Apple M3 Pro`
- ✅ **Model Loading**: `whisper_model_load: model size = 487.01 MB`
- ✅ **Stream Processing**: Progress updates showing active transcription

## Recommended Configuration

For your Apple M3 Pro system:

```
Model: small (Whisper.cpp - METAL ACCELERATION)
Device: metal
Language: auto
Quality: audio_only
```

### 3. Device Selection Recommendations

#### For Best Performance on Apple Silicon:

**Option A: Use MPS (Recommended)**
```
Device: auto or mps
Model: small (Whisper)
```
- PyTorch MPS acceleration (~2-3x speedup)
- Automatic CPU fallback for sparse tensor issues
- Most reliable option

**Option B: Use CPU with faster-whisper**
```
Device: cpu
Model: small (Faster-Whisper)
```
- ~4x speedup vs standard CPU Whisper
- 50% lower memory usage
- Most stable option

**Option C: Manual whisper.cpp Installation**
```bash
# Advanced users only - requires CMake and build tools
pip install whisper-cpp-python
```
- Potential ~15x speedup with Metal
- Requires manual compilation
- May have compatibility issues

### 4. Current Status
- ✅ **MPS Acceleration**: Working with automatic CPU fallback
- ✅ **CPU Processing**: Fully functional
- ✅ **Error Recovery**: Robust fallback system
- ⚠️ **Metal via whisper.cpp**: Optional (requires manual setup)

## Testing Your Setup

Run this test to verify your acceleration:

```bash
cd /path/to/Stream-Whisperer-1.0.8
python debug_device_detection.py
```

## Recommended Configuration

For your Apple Silicon system, use these settings:

```
Model: small (Whisper - GPU/MPS)
Device: auto
Language: auto
Quality: audio_only
```

This provides:
- ✅ Hardware acceleration when possible
- ✅ Automatic fallback to CPU when needed  
- ✅ Optimal balance of speed and compatibility
- ✅ Robust error handling

## Next Steps

1. **Test MPS Configuration**: Try device="auto" or "mps" with standard Whisper
2. **Monitor Performance**: Check if you get acceptable transcription speed
3. **Optional Metal Setup**: Only attempt whisper.cpp if you need maximum performance

The enhanced fallback system ensures you'll always get working transcription, even if the optimal acceleration isn't available.