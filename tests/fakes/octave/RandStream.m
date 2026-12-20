% SPDX-License-Identifier: Apache-2.0
function s = RandStream(varargin)
%RANDSTREAM Test shim for GNU Octave, which has no RandStream: rand(s) and randn(s) then
%   draw one number from Octave's global generator. Only for noise-free test scenarios
%   (no voltage noise, no dropout), where the draws do not affect the result.
s = 1;
end
