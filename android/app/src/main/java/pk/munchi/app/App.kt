package pk.munchi.app

import android.app.Application
import android.content.Context
import android.util.Base64
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import pk.munchi.app.link.Link
import pk.munchi.app.link.Pairing

class App : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    val link by lazy { Link(scope) }
    val saved by lazy { Saved(this) }
}

/** What the app remembers. Private to the app and never backed up. */
class Saved(context: Context) {
    private val store = context.getSharedPreferences("munchi", Context.MODE_PRIVATE)

    var pairing: Pairing?
        get() = store.getString("key", null)?.let { Pairing(Base64.decode(it, Base64.NO_WRAP), store.getString("relay", "") ?: "") }
        set(value) = store.edit().apply {
            if (value == null) remove("key").remove("relay")
            else putString("key", Base64.encodeToString(value.key, Base64.NO_WRAP)).putString("relay", value.relay)
        }.apply()

    var speaks: Boolean
        get() = store.getBoolean("speaks", true)
        set(value) = store.edit().putBoolean("speaks", value).apply()

    var buzzes: Boolean
        get() = store.getBoolean("buzzes", true)
        set(value) = store.edit().putBoolean("buzzes", value).apply()
}
