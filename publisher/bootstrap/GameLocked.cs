using System;
using System.Windows.Forms;

internal static class GameLocked
{
    [STAThread]
    private static void Main()
    {
        MessageBox.Show(
            "This game package is encrypted.\n\n" +
            "Open SecurePlay DRM, select this game in the catalog or import its package, " +
            "then enter your activation code and choose Activate and Play. " +
            "The game must be released before you can play.",
            "Game Locked — SecurePlay DRM",
            MessageBoxButtons.OK,
            MessageBoxIcon.Information);
    }
}
