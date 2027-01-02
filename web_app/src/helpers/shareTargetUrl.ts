/** The share sheet opens the manifest's `share_target` action with its fields
 *  in the query before the `#` (`/?share_text=...#/cookbook`), where hash
 *  routing never looks. Returns the address that puts them on the cookbook
 *  route, or null when the address isn't a share. */
export function shareTargetUrl(location: { pathname: string; search: string }): string | null {
    const params = new URLSearchParams(location.search);
    const isShare = ['share_title', 'share_text', 'share_url'].some((key) => params.has(key));
    return isShare ? `${location.pathname}#/cookbook?${params.toString()}` : null;
}
