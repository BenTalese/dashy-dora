import { describe, expect, it } from 'vitest';
import { readSharedPost, withoutLinks } from 'src/helpers/sharedPost';

describe('readSharedPost', () => {
    it('spots a bare Facebook link', () => {
        expect(readSharedPost('https://www.facebook.com/share/p/abc/')).toEqual({
            platform: 'Facebook', url: 'https://www.facebook.com/share/p/abc/', linkOnly: true,
        });
    });

    it('sees through the teaser RedNote wraps around its link', () => {
        const post = readSharedPost(
            '番茄炒蛋 超级下饭… http://xhslink.com/a/Xy1，复制本条信息，打开【小红书】App查看精彩内容！');
        expect(post).toEqual({ platform: 'RedNote', url: 'http://xhslink.com/a/Xy1', linkOnly: true });
    });

    it('knows a caption that came with its link', () => {
        const post = readSharedPost(
            'Creamy pasta\n400g penne\n1 cup cream\nBoil and stir.\nhttps://www.instagram.com/p/abc');
        expect(post?.platform).toBe('Instagram');
        expect(post?.linkOnly).toBe(false);
    });

    it('ignores ordinary recipe sites and lookalike hosts', () => {
        expect(readSharedPost('https://www.recipetineats.com/lasagne')).toBeNull();
        expect(readSharedPost('https://notfacebook.com/x')).toBeNull();
        expect(readSharedPost('2 eggs')).toBeNull();
    });
});

describe('withoutLinks', () => {
    it('leaves nothing of a bare link', () => {
        expect(withoutLinks(' https://fb.watch/abc ')).toBe('');
    });
});
