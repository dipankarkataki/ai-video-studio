"""The production pipeline, one module per step. Every function runs in a project's background queue
(jobs.submit) and saves its progress to project.json, so a crash, restart or quota stop never loses finished work.
Callers use `pipeline.<name>`; the names are re-exported here."""
from app.pipeline.saved import Call
from app.pipeline.jobs import (
    requeue, retry_paused,
    pause_queue,
    continue_queue,
    cancel_queued,
    queue_of,  # noqa: F401
    _channel_brief,
    _log,
    _p,
    _parallel,
    _progress,
    QUEUE,
    _set_job,
    _update_shot,
    approve,
    delete_rejected,
    set_stage,
    stop,
    submit,
)
from app.pipeline.research import (  # noqa: F401
    _write_research_files,
    run_research,
)
from app.pipeline.script import (  # noqa: F401
    review_script,
    _script_for_llm,
    script_markdown,
    write_script,
)
from app.pipeline.voice import (  # noqa: F401
    _record_beats,
    _resolve_sfx,
    _spoken_tags,
    _without_tags,
    cast_characters,
    record_voice,
)
from app.pipeline.assemble import (  # noqa: F401
    _pick_music,
    _scene_bed,
    _write_quality_report,
    assemble,
    design_sound,
    redesign_sound,
    set_scene_sound,
)
from app.pipeline.images import (  # noqa: F401
    _draw,
    _image_refs,
    _maybe_revise,
    _render_image,
    _resume_test_image,
    _scene_context,
    approve_test_image,
    generate_images,
    make_test_image,
    pending_images,
    plan_and_test_image,
    plan_chars_only,
    regenerate_image,
    reject_image_now,
    write_scene_plan,
)
from app.pipeline.talking import (  # noqa: F401
    make_talking_clip,
    use_talking_clip,
)
from app.pipeline.narrator import (  # noqa: F401
    make_narrator_clips,
    use_narrator_circle,
)
from app.pipeline.clips import (  # noqa: F401
    _animate,
    _render_clip,
    approve_test_video,
    cost_estimate,
    generate_clips,
    make_test_video,
    pending_clips,
    regenerate_clip,
    reject_clip_now,
    start_test_video,
)
from app.pipeline.publish import (  # noqa: F401
    SOCIAL,
    YT_DESC_MAX,
    YT_TITLE_MAX,
    _cut,
    _finalize_part,
    _fit_jpg,
    _gcd,
    _norm_text,
    _save_jpg,
    _social_plain,
    choose_thumbnail,
    draw_titled,
    thumbnail_choices,
    _yt_clean,
    add_title,
    finalize,
    fit_youtube,
    make_social,
    make_thumbnails,
    redo_social,
    redo_title_thumbnail,
    draw_concept,
    use_concept,
    write_youtube_files,
)
from app.pipeline.scenes import (  # noqa: F401
    EDITABLE_STAGES,
    _after_scene_change,
    _beat_key,
    _delete_scene_media,
    _keep_style_ref,
    _merge_resolved,
    _replan_scene,
    add_scene,
    delete_scene,
    edit_scene,
    remade_by_edit,
    fill_new_scene,
)
from app.pipeline.resume import (  # noqa: F401
    resume,
)
