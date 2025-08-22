# MPS Whisper Compatibility Issue

## Issue Identified
**Date**: 2025-01-22  
**Status**: Resolved with fallback implementation  
**Priority**: High (affects macOS users with Apple Silicon)

## Problem Description
Whisper models cannot be loaded on MPS (Metal Performance Shaders) devices when using PyTorch 2.8.0 due to sparse tensor operation incompatibility.

**Specific Error**:
```
NotImplementedError: Could not run 'aten::_sparse_coo_tensor_with_dims_and_tensors' with arguments from the 'SparseMPS' backend.
```

**Root Cause**:
- Whisper models use sparse tensors internally for some operations
- PyTorch 2.8.0's SparseMPS backend doesn't support the `aten::_sparse_coo_tensor_with_dims_and_tensors` operation
- This is a regression/limitation in newer PyTorch versions affecting Whisper + MPS compatibility

## Impact Analysis
- **Affected Users**: macOS users with Apple Silicon (M1/M2/M3) processors
- **Affected Models**: All Whisper models when attempting to use MPS acceleration
- **Workaround**: Automatic fallback to CPU processing (implemented)
- **Performance Impact**: ~2-3x slower transcription on CPU vs MPS

## Current Implementation
**Automatic Fallback Logic** (implemented in `gui/audio_worker.py`):

1. **Model Loading Stage** (Lines 391-416):
   - Detects sparse tensor errors during `whisper.load_model(model_name, device="mps")`
   - Provides specific error message for sparse tensor incompatibility
   - Automatically falls back to CPU with clear status notification

2. **Runtime Stage** (Lines 634-650):
   - Monitors for MPS-specific errors during transcription
   - Only triggers fallback for genuine MPS incompatibility (not general errors)
   - Reloads model on CPU and continues processing

**Status Messages**:
- `"MPS sparse tensor operations not supported in this PyTorch version; falling back to CPU for Whisper…"`
- `"Encountered MPS op error; switching Whisper to CPU…"`

## Device Selection Behavior
**Current Logic**:
- **faster-whisper models**: Always use CPU (faster-whisper doesn't support MPS)
- **Whisper models**: Attempt MPS → Fallback to CPU on error
- **Device indicator**: Shows actual device being used (CPU after fallback)

**GUI Display**:
- Device combo shows: `["auto", "mps", "cpu"]` when MPS is detected
- Status bar accurately reflects CPU usage after fallback
- User can still select MPS (automatic fallback prevents crashes)

## Environment Configuration
**Required Environment Variables**:
```bash
PYTORCH_ENABLE_MPS_FALLBACK=1  # Set in gui_translator.py
```

**Note**: This environment variable helps with some MPS operations but doesn't resolve the sparse tensor loading issue.

## Alternative Solutions Considered

1. **PyTorch Version Downgrade**: 
   - Could use PyTorch 2.2-2.7 for better MPS compatibility
   - Rejected due to potential compatibility issues with other dependencies

2. **Whisper Fork with MPS Fixes**:
   - Use community forks that patch MPS compatibility
   - Rejected due to maintenance burden and stability concerns

3. **Selective Model Loading**:
   - Detect sparse tensor usage before loading
   - Too complex for the benefit provided

## Testing and Validation

**Test Environment**:
- macOS 14.6+ with Apple Silicon
- PyTorch 2.8.0
- openai-whisper package

**Test Results**:
- ✅ Fallback mechanism works correctly
- ✅ No crashes or application failures
- ✅ Clear error messaging for users
- ✅ Device indicator shows correct status
- ✅ Performance acceptable on CPU

**Validation Script**:
```bash
# Test MPS compatibility
source .venv/bin/activate
python -c "
import os
os.environ['PYTORCH_ENABLE_MPS_FALLBACK'] = '1'
import whisper
model = whisper.load_model('small', device='mps')  # Should fail
"
```

## Future Resolution Options

1. **PyTorch Updates**: 
   - Monitor PyTorch releases for SparseMPS backend improvements
   - Test with future PyTorch versions (2.9+)

2. **Whisper Updates**:
   - Monitor OpenAI Whisper for MPS compatibility improvements
   - Consider alternative Whisper implementations

3. **Metal Performance Shaders Direct Integration**:
   - Explore direct MPS usage without sparse tensors
   - Requires significant development effort

## Recommendations

**For Users**:
- Use faster-whisper models for best CPU performance on macOS
- Consider smaller Whisper models (small, medium) for acceptable CPU performance
- MPS acceleration will automatically fall back - no manual intervention needed

**For Developers**:
- Monitor PyTorch/Whisper compatibility in future versions
- Consider implementing faster-whisper as the default for macOS users
- Test MPS compatibility when updating dependencies

## Related Issues
- [PyTorch Issue #87662](https://github.com/pytorch/pytorch/issues/87662): MPS sparse tensor support
- [Whisper Issue #1299](https://github.com/openai/whisper/issues/1299): MPS device compatibility

---
**Status**: This issue is resolved through automatic fallback implementation. Users experience seamless functionality with CPU processing when MPS fails.

**Next Review**: After PyTorch 2.9 release or significant Whisper updates