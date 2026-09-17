//! ASC CDL (American Society of Cinematographers Color Decision List) implementation.
//! Formula: Out = ((In * Slope) + Offset) ^ Power, followed by Luma Saturation.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct AscCdl {
    pub slope: [f32; 3],
    pub offset: [f32; 3],
    pub power: [f32; 3],
    pub saturation: f32,
}

impl Default for AscCdl {
    fn default() -> Self {
        Self {
            slope: [1.0, 1.0, 1.0],
            offset: [0.0, 0.0, 0.0],
            power: [1.0, 1.0, 1.0],
            saturation: 1.0,
        }
    }
}

impl AscCdl {
    pub fn new(slope: [f32; 3], offset: [f32; 3], power: [f32; 3], saturation: f32) -> Self {
        Self {
            slope,
            offset,
            power,
            saturation,
        }
    }

    /// Applies CDL transformation to a single normalized [0.0, 1.0] RGB triple
    #[inline]
    pub fn apply(&self, rgb: [f32; 3]) -> [f32; 3] {
        let mut out = [0.0f32; 3];

        for i in 0..3 {
            // 1. Slope & Offset (clamped to non-negative)
            let mut val = (rgb[i] * self.slope[i]) + self.offset[i];
            if val < 0.0 {
                val = 0.0;
            }

            // 2. Power
            if val > 0.0 && (self.power[i] - 1.0).abs() > 0.0001 {
                val = val.powf(self.power[i]);
            }
            out[i] = val;
        }

        // 3. Saturation (Rec.709 Luma: 0.2126 R + 0.7152 G + 0.0722 B)
        if (self.saturation - 1.0).abs() > 0.0001 {
            let luma = (0.2126 * out[0]) + (0.7152 * out[1]) + (0.0722 * out[2]);
            for i in 0..3 {
                out[i] = luma + self.saturation * (out[i] - luma);
            }
        }

        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_identity_cdl() {
        let cdl = AscCdl::default();
        let input = [0.5f32, 0.2f32, 0.8f32];
        let output = cdl.apply(input);
        assert!((output[0] - input[0]).abs() < 1e-5);
        assert!((output[1] - input[1]).abs() < 1e-5);
        assert!((output[2] - input[2]).abs() < 1e-5);
    }

    #[test]
    fn test_exposure_slope() {
        let cdl = AscCdl::new([2.0, 2.0, 2.0], [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], 1.0);
        let input = [0.25f32, 0.4f32, 0.1f32];
        let output = cdl.apply(input);
        assert!((output[0] - 0.50).abs() < 1e-5);
        assert!((output[1] - 0.80).abs() < 1e-5);
        assert!((output[2] - 0.20).abs() < 1e-5);
    }

    #[test]
    fn test_desaturation() {
        let cdl = AscCdl::new([1.0, 1.0, 1.0], [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], 0.0);
        let input = [1.0f32, 0.0f32, 0.0f32]; // Pure red
        let output = cdl.apply(input);
        // Red luma = 0.2126
        assert!((output[0] - 0.2126).abs() < 1e-4);
        assert!((output[1] - 0.2126).abs() < 1e-4);
        assert!((output[2] - 0.2126).abs() < 1e-4);
    }
}
