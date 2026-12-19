import { spotService } from '../api/spotService';

export const fetchSpotConfig = () => spotService.getConfig();

export const controlSpotAction = (action: string, value?: number) =>
  spotService.control({ action, value });

export const controlSpotFocus = (steps: number) => spotService.focus(steps);

export const controlSpotActuator = (step: number) => spotService.actuator(step);

export const fetchSpotImageResponse = async (configuredPath?: string, loadedReceipt?: string): Promise<Response> => {
  const path = spotService.getImageUrl(configuredPath);
  let url = `${path}?t=${Date.now()}`;
  // The unmodified dashboard and the snapshot endpoint keep the existing protocol.
  const trial = new URLSearchParams(window.location.search).get('spotNext') ?? '1';
  if (path.endsWith('/api/spot/live_image.jpg') && (trial === '1' || trial === 'trace')) {
    const after = trial === '1' && loadedReceipt && /^spotimg_[0-9]{8}T[0-9]{12}Z_[0-9a-f]{32}$/.test(loadedReceipt)
      ? loadedReceipt : 'start';
    url += `&after=${after}`;
  }
  return fetch(url, { cache: 'no-store' });
};
