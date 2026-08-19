CONTENT FOLDER
==============

One subfolder = one post. Put the images and a post.txt inside it.

    content/
        my-first-post/
            photo.jpg          <- optional, several images = carousel/album
            post.txt
        my-second-post/
            a.jpg
            b.jpg
            post.txt

post.txt looks like this. Everything above the --- line is optional settings,
everything below it is the caption:

    title: Headline for Reddit and Tumblr
    link: https://your-site.com/the-article
    tags: #tag1 #tag2 #tag3
    targets: facebook, threads, x, tumblr, reddit
    subreddits: yoursubreddit, anothersub
    comment: Read the full article: {link} {tags}
    flair: Discussion
    nsfw: no
    ---
    This is the caption / body of the post.
    Blank lines are kept.

Header reference
----------------
title       Used as the Reddit submission title and the Tumblr heading.
            Reddit requires one - if missing, the first line of the body is used.
link        Your website URL. Added to the end of the post text, and available
            as {link} inside the comment template.
tags        Hashtags. '#' is optional, commas or spaces both work.
targets     Which accounts get this post. Accepts platform names (facebook, x,
            threads, tumblr, reddit) or specific account ids from accounts.json.
            Leave it out to post to every enabled account.
subreddits  Reddit only. One submission per subreddit listed.
comment     The automatic first comment on your own post. Placeholders:
            {link} {tags} {title} {body}. Overrides auto_comment in accounts.json.
flair       Reddit only. Must match a flair the subreddit offers.
nsfw        Reddit only. yes/no.

A folder with no post.txt still works if it contains images - it just posts the
images with no caption. You can also use post.json with the same field names.

Once a folder has been posted to an account it is never posted there again,
even if you restart the tool. Delete data/state.sqlite3 to reset that memory.
