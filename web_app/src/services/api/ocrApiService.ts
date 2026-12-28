import AxiosHttpClient from './axiosHttpClient';

/** Reading the text off a photo, on the server. `unavailable` means the engine
 *  isn't installed there (the desktop build doesn't carry it). */
export type OcrStatus = 'unavailable' | 'ready';

export default class OcrApiService {
    private httpClient = new AxiosHttpClient();

    getStatusAsync = async (): Promise<OcrStatus> =>
        (await this.httpClient.get<{ status: OcrStatus }>('/ocr')).status;

    /** One photo → its text, in reading order. */
    readAsync = async (image: Blob): Promise<string> => {
        const form = new FormData();
        form.append('image', image, 'recipe.jpg');
        const res = await this.httpClient.post<{ text: string }, FormData>(
            '/ocr/read', form, { timeoutMs: 60_000 },
        );
        return res.text;
    };
}
